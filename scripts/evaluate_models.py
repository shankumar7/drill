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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?")
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    version = args.version or max(p.parent.name for p in MODELS.glob("*/manifest.json"))
    if manifest(version)["smoke"]:
        print("SMOKE ONLY. 30 takes are far too few. No independent accuracy estimate.")
    print(json.dumps(evaluate(version, args.root), indent=2, allow_nan=False))
