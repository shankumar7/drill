"""Local experiments. Test performers and take fingerprints are frozen on first use."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from backend.drill.evaluator import evaluate, main_result
from backend.drill.take import load_take
from backend.pose.estimators import PoseCache, RtmPoseEstimator
from .dataset import MODELS, ROOT, scan, DRILLS, FAULTS
from .sequence import D, F, samples, target


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(path, meta):
    videos = {}
    for video in sorted(path.glob("*.mp4")):
        with video.open("rb") as stream:
            videos[video.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return digest([str(path.resolve()), videos, {k: v for k, v in meta.items() if k != "review"}])


def partition(rows, smoke, manifest):
    if smoke:
        return rows, rows
    people = sorted({m["performer"] for _, m, _ in rows}, key=digest)
    if len(people) < 3:
        raise ValueError("Need at least three independent performers")
    if not manifest.exists():
        held = people[:max(1, len(people)//5)]
        with manifest.open("x") as f:
            json.dump(dict(people=held, takes=[key for _, m, key in rows if m["performer"] in held]), f)
    fixed = read(manifest)
    test = [r for r in rows if r[2] in fixed["takes"]]
    if sorted(r[2] for r in test) != sorted(fixed["takes"]):
        raise ValueError("Frozen test data changed or missing")
    return [r for r in rows if r[1]["performer"] not in fixed["people"]], test


class CachedPose:
    name = "rtmpose-halpe26:balanced"
    schema = "halpe26"
    engine = None

    def __call__(self, image):
        if self.engine is None:
            self.engine = RtmPoseEstimator()
        return self.engine(image)


def prepare(rows):
    estimator = CachedPose()
    cache = PoseCache(ROOT / "app/cache/pose")
    groups = []
    for path, meta, key in rows:
        take = load_take(path, estimator, cache)
        # Never combine uncertain audio alignment into a rule judgement.
        if len(take.videos) > 1 and not all(take.aligned.values()):
            aligned = {view for view, ok in take.aligned.items() if ok}
            if not aligned:
                aligned = {next(iter(take.videos))}
        else:
            aligned = set(take.videos)
        for phase in meta.get("phases") or [{}]:
            obs = [o for o in take.observations if phase.get("start", -np.inf) <= o.t <= phase.get("end", np.inf)]
            result = main_result(evaluate([o for o in obs if o.view in aligned], take.expected), take.expected) if take.expected else None
            views = list(samples(obs))
            if not views:
                raise ValueError(f"No usable Halpe-26 sequence in {path}")
            rule = {}
            if result and result.complete:
                rule = {r.rule.id: int(r.status == "fail") for r in result.rules if r.score is not None}
                if result.verdict in ("PASS", "NEEDS WORK", "WRONG POSITION"):
                    rule["correct"] = int(result.passed)
            groups.append(dict(key=key, path=str(path), rule=rule, views=views,
                               y=target(path.parent.name, phase or meta)))
    return groups


def flatten(groups):
    return [np.stack(col) for col in zip(*[(x, stats, g["y"]) for g in groups for x, stats in g["views"]])]


def boosting(train, test):
    from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
    models = {}
    x, y = train
    for j in [0, *range(D, y.shape[1])]:
        values = y[:, :D].argmax(1) if j == 0 else y[:, j]
        known = np.isfinite(values)
        if len(np.unique(values[known])) < 2:
            continue
        cls = GradientBoostingRegressor if j > D+F else GradientBoostingClassifier
        model = models[j] = cls(n_estimators=40, max_depth=2, random_state=42).fit(x[known], values[known])
    return tree_predict(models, test), models


def tree_predict(models, test):
    out = np.full((len(test), D+F+4), np.nan)
    for j, model in models.items():
        if j == 0:
            out[:, :D] = 0
            out[:, model.classes_] = model.predict_proba(test)
        elif j <= D+F:
            out[:, j] = model.predict_proba(test)[:, 1]
        else:
            out[:, j] = model.predict(test)
    return out


def run(root, smoke=False, epochs=30):
    import joblib
    import torch
    from .network import train, predict
    from .metrics import measure
    MODELS.mkdir(exist_ok=True)
    rows = [(p, m, fingerprint(p, m)) for p, m, label in scan(root)
            if label in ("correct", "incorrect") or (smoke and label == "unlabelled")]
    if not rows:
        raise ValueError("No usable takes. Label recordings or use --smoke on reference footage.")
    training, held = partition(rows, smoke, MODELS / "holdout.json")
    if smoke:
        print("SMOKE ONLY. 30 reference takes are far too few for real accuracy. Training data reused.")
    if epochs < 1:
        raise ValueError("Epochs must be positive")
    groups = prepare(training)
    test = groups if smoke else prepare(held)
    x, stats, y = flatten(groups)
    xt, st, _ = flatten(test)
    baseline, trees = boosting((stats, y), st)
    model, device = train(x, y, epochs, 42)
    predictions = predict(model, xt)
    supported = [j for j in range(D, y.shape[1]) if len(np.unique(y[np.isfinite(y[:, j]), j])) >= 2]
    predictions[:, [j for j in range(D, y.shape[1]) if j not in supported]] = np.nan
    date = datetime.now(timezone.utc)
    version = date.strftime("%Y%m%dT%H%M%S%fZ")
    folder = MODELS / version
    folder.mkdir()
    torch.save(model.state_dict(), folder / "network.pt")
    joblib.dump(trees, folder / "baseline.joblib")
    save(folder / "takes.json", {"training": [k for _, _, k in training], "evaluation": [k for _, _, k in held]})
    metrics = {name: measure(test, outputs) for name, outputs in (("boost", baseline), ("cnn", predictions))}
    quality_drills = [d for d in DRILLS if {m["label"] for p, m, _ in training
                      if p.parent.name == d and "label" in m} >= {"correct", "incorrect"}]
    if not smoke:
        train_pred = predict(model, x)
        train_pred[:, [j for j in range(D, y.shape[1]) if j not in supported]] = np.nan
        flags = set(measure(groups, train_pred)["review"])
        save(MODELS / "review.json", {str(p.resolve()): k for p, _, k in training if k in flags})
    manifest = dict(baseline_hash=hashlib.sha256((folder / "baseline.joblib").read_bytes()).hexdigest(),
                    weights=hashlib.sha256((folder / "network.pt").read_bytes()).hexdigest(),
                    comparison=digest([(g["key"], g["rule"]) for g in test]),
                    quality_drills=quality_drills, version=version, date=date.isoformat(), smoke=smoke, dataset=digest([k for _, _, k in rows]),
                    holdout=digest([k for _, _, k in held]), train_takes=len(training), test_takes=len(held),
                    supported=supported, drills=DRILLS, faults=list(FAULTS), metrics=metrics,
                    config=dict(device=device, epochs=epochs, seed=42, pose=CachedPose.name, threshold=.85))
    save(folder / "manifest.json", manifest)
    print(version, device, len(training), "training takes,", len(held), "evaluation takes")
    return manifest
