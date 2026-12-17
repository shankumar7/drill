"""Re-evaluate a saved experiment without refitting on test performers."""
import argparse
import json
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.ml.pipeline import MODELS, ROOT, scan, fingerprint, partition, prepare, digest, flatten
from backend.ml.registry import manifest, verify
from backend.ml.metrics import measure
from backend.ml.network import network, predict, torch
from backend.ml.sequence import D, F


def evaluate(version, root):
    record = manifest(version)
    smoke = record["smoke"]
    root = root or ROOT / "footage" / ("Drill Footages/Dataset" if smoke else "Recordings")
    rows = [(p, m, fingerprint(p, m)) for p, m, label in scan(root)
            if label in ("correct", "incorrect") or (smoke and label == "unlabelled")]
    if not smoke and not (MODELS / "holdout.json").is_file():
        raise ValueError("Missing frozen holdout")
    _, test = partition(rows, smoke, MODELS / "holdout.json")
    if digest([k for _, _, k in test]) != record["holdout"]:
        raise ValueError("Wrong test set")
    groups = prepare(test)
    x, stats, _ = flatten(groups)
    model = network()
    model.load_state_dict(torch.load(verify(record), map_location="cpu", weights_only=True))
    y = predict(model.eval(), x)
    y[:, [j for j in range(D, D+F+4) if j not in record["supported"]]] = np.nan
    import joblib
    from backend.ml.pipeline import tree_predict
    import hashlib
    baseline = MODELS / version / "baseline.joblib"
    if hashlib.sha256(baseline.read_bytes()).hexdigest() != record["baseline_hash"]:
        raise ValueError("Baseline changed")
    trees = joblib.load(baseline)
    return dict(version=version, smoke=smoke, cnn=measure(groups, y),
                boost=measure(groups, tree_predict(trees, stats)))


def review(root):
    """Prioritise new recordings without changing their labels or touching test performers."""
    from backend.ml.registry import active, load
    from backend.ml.pipeline import read, save
    version = active()
    if not version:
        raise ValueError("No active model. Review unlabelled recordings manually.")
    record, model = load(version)
    reserved = read(MODELS / "holdout.json")["people"]
    rows = [(p, m, fingerprint(p, m)) for p, m, state in scan(root)
            if state != "broken" and m.get("finished") and m.get("performer")
            and m["performer"] not in reserved]
    if not rows:
        print("No eligible recordings")
        return
    groups = prepare(rows)
    x, _, _ = flatten(groups)
    y = predict(model, x)
    y[:, [j for j in range(D, D+F+4) if j not in record["supported"]]] = np.nan
    flagged = set(measure(groups, y)["review"])
    save(MODELS / "review.json", {str(p.resolve()): key for p, _, key in rows if key in flagged})
    print(version, len(flagged), "takes flagged for instructor review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    if args.review:
        review(args.root or ROOT / "footage/Recordings")
        sys.exit(0)
    version = args.version or max(p.parent.name for p in MODELS.glob("*/manifest.json"))
    if manifest(version)["smoke"]:
        print("SMOKE ONLY. 30 takes are far too few. No independent accuracy estimate.")
    print(json.dumps(evaluate(version, args.root), indent=2, allow_nan=False))
