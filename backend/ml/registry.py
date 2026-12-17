"""Only a deliberate Settings action may change the active version."""
from functools import lru_cache
import hashlib
import re
import numpy as np

from backend.drill.take import EXPECTED_POSITION
from .dataset import MODELS, FAULTS, DRILLS
from .pipeline import read, save
from .sequence import samples, D


def beats(candidate, current=None):
    if candidate["smoke"] or candidate["drills"] != list(DRILLS) or candidate["faults"] != list(FAULTS):
        return False
    check = candidate["metrics"]["cnn"]["correct"]
    score, rules = check["matched"], check["rules"]
    if not (score["n"] == rules["n"] and 0 < score.get("positives", 0) < score["n"]
            and score["accuracy"] > rules["accuracy"]):
        return False
    if current is None:
        return True
    old = current["metrics"]["cnn"]["correct"]["matched"]
    return (candidate["holdout"] == current["holdout"] and candidate["comparison"] == current["comparison"]
            and score["accuracy"] > old["accuracy"])


def manifest(version):
    if not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z", version):
        raise ValueError("Unknown model version")
    record = read(MODELS / version / "manifest.json")
    if record["version"] != version:
        raise ValueError("Version mismatch")
    return record


def active():
    path = MODELS / "active.json"
    return read(path)["version"] if path.exists() else None


def verify(record):
    path = MODELS / record["version"] / "network.pt"
    if hashlib.sha256(path.read_bytes()).hexdigest() != record["weights"]:
        raise ValueError("Model changed")
    return path


def promote(version):
    current = active()
    record = manifest(version)
    if not beats(record, manifest(current) if current else None):
        return False
    from .pipeline import digest
    split = read(MODELS / version / "takes.json")
    fixed = read(MODELS / "holdout.json")
    if (set(split["training"]) & set(split["evaluation"]) or
            digest(split["evaluation"]) != record["holdout"] or
            sorted(split["evaluation"]) != sorted(fixed["takes"])):
        return False
    verify(record)
    save(MODELS / "active.json", {"version": version})
    return True


@lru_cache(maxsize=1)
def load(version):
    import torch
    from .network import network
    record = manifest(version)
    if not beats(record):
        raise ValueError("Not eligible")
    model = network()
    model.load_state_dict(torch.load(verify(record), map_location="cpu", weights_only=True))
    return record, model.eval()


def messages(record, row, commanded, result):
    """Structured hints only. Never modify a rule result or infer a hidden joint."""
    threshold = max(.85, record["config"]["threshold"])
    version = record["version"]
    hints = []
    i = int(row[:D].argmax())
    drill = DRILLS[i]
    position = EXPECTED_POSITION.get(drill.lower())
    if not np.isfinite(row).all() or row[i] < threshold:
        return hints
    if commanded != position:
        hints.append(("different", drill, version, float(row[i])))
    if position is None and D in record["supported"] and drill in record["quality_drills"]:
        prob = float(row[D])
        if max(prob, 1-prob) >= threshold:
            hints.append(("estimate", "correct" if prob >= .5 else "incorrect", version, max(prob, 1-prob)))
    if result and position == commanded:
        visible = {r.rule.id for r in result.rules if r.score is not None and r.status != "fail"}
        for j, key in enumerate(FAULTS, D+1):
            if key in visible and j in record["supported"] and row[j] >= threshold:
                hints.append(("fault", FAULTS[key], version, float(row[j])))
    return hints


def advise(observations, commanded, result):
    version = active()
    if not version:
        return []
    from .network import predict
    record, model = load(version)
    x = [seq for seq, _ in samples(observations)]
    if not x:
        return []
    return messages(record, predict(model, x).mean(0), commanded, result)
