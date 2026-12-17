import json
import numpy as np
import pytest

from backend.ml.dataset import DRILLS, FAULTS, valid, scan
from backend.ml.metrics import binary
from backend.ml.pipeline import partition
from backend.ml.registry import beats, messages
from backend.ml.sequence import D, F, target, augment
from backend.drill.rules import Position


def test_labels_and_broken_take(tmp_path):
    assert valid(dict(performer="P023", label="incorrect", faults=["heels_together"]))
    assert not valid(dict(performer="Someone", label="correct"))
    assert not valid(dict(performer="P123", label="correct", faults=["heels_together"]))
    assert not valid(dict(performer="P123", label="incorrect", faults=["unknown"]))
    folder = tmp_path / "Savdhan/take_1"
    folder.mkdir(parents=True)
    (folder / "take.json").write_text("{")
    assert list(scan(tmp_path)) == [(folder, {}, "broken")]


def test_performer_split_is_frozen(tmp_path):
    file = tmp_path / "holdout.json"
    rows = [(None, {"performer": f"P{i:03}"}, str((i, j))) for i in range(8) for j in range(2)]
    train, held = partition(rows, False, file)
    assert not {m["performer"] for _, m, _ in train} & {m["performer"] for _, m, _ in held}
    assert partition(rows + [(None, held[0][1], "new")], False, file) == (train, held)
    with pytest.raises(ValueError):
        partition(train, False, file)


def test_gate_and_suppression():
    from copy import deepcopy
    score = dict(n=10, positives=5, accuracy=.9)
    record = dict(version="v", smoke=False, drills=list(DRILLS), faults=list(FAULTS), holdout="a",
                  comparison="b", supported=[D], quality_drills=["Visharjan"], config={"threshold": .85},
                  metrics={"cnn": {"correct": {"matched": score, "rules": dict(score, accuracy=.7)}}})
    assert beats(record)
    assert not beats(dict(record, smoke=True))
    assert not beats(record, record)
    old = deepcopy(record)
    old["metrics"]["cnn"]["correct"]["matched"]["accuracy"] = .8
    assert beats(record, old)
    assert not beats(record, dict(old, holdout="different"))
    row = np.zeros(D+F+4)
    assert not messages(record, row, Position.SAVDHAN, None)
    assert not messages(record, row * np.nan, Position.SAVDHAN, None)
    row[DRILLS.index("Visharjan")] = .95
    row[D] = .92
    assert messages(record, row, Position.SAVDHAN, None)[1] == ("estimate", "correct", "v", .92)


def test_mirror_and_unknown_targets():
    y = target("Dayne_Mudh", dict(label="incorrect", faults=["turn_right"], turn_degrees=95))
    _, mirrored = augment(np.zeros((48, 83)), y, np.random.default_rng(2))
    assert DRILLS[mirrored[:D].argmax()] == "Bayne_Mudh"
    assert mirrored[D+1+list(FAULTS).index("turn_left")] == 1 and mirrored[-1] < 0
    assert np.isnan(target("Savdhan", {})[D:]).all()
    assert binary(np.array([1., 0., np.nan]), np.array([.9, .1, .5]))["ece"] == pytest.approx(.1)


def test_corrupt_nested_camera_settings(tmp_path, monkeypatch):
    from desktop.settings import Settings
    monkeypatch.setenv("DRILLEVAL_HOME", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps(dict(cameras={"front": None},
        camera_rotation={"front": "bad"}, camera_mirror={"front": "false"}, record_resolution="bad")))
    settings = Settings.load()
    assert settings.camera_kwargs("front") == {"rotation": 0, "mirror": False}
    assert settings.cameras.get("front", "") == "" and settings.record_resolution == "1280x720"


def test_non_applicable_and_missing_annotations_are_masked():
    y = target("Savdhan", {"label": "correct"})
    assert np.isnan(y[D+1+list(FAULTS).index("turn_right")])
    assert y[D+1+list(FAULTS).index("heels_together")] == 0
    assert np.isnan(y[-3:]).all()


def test_temporal_heads_train_with_partial_labels():
    from backend.ml.network import train, predict
    x = np.random.default_rng(1).normal(size=(4, 48, 83)).astype("float32")
    y = np.stack([target("Dayne_Mudh", dict(label="incorrect", faults=["turn_right"], turn_degrees=70)),
                  target("Dayne_Mudh", dict(label="correct", turn_degrees=90)),
                  target("Tezz_Chal", dict(label="correct", step_seconds=.5, pace_cm=76)),
                  target("Tezz_Chal", dict(label="incorrect", faults=["pace_length"], pace_cm=60))])
    model, _ = train(x, y, 1, 42)
    out = predict(model, x)
    assert out.shape == y.shape and np.isfinite(out).all()
    assert np.allclose(out[:, :D].sum(1), 1)


def test_review_keeps_reserved_performers_out(tmp_path, monkeypatch):
    from scripts import evaluate_models as ev
    from backend.ml import registry
    monkeypatch.setattr(ev, "MODELS", tmp_path)
    (tmp_path / "holdout.json").write_text(json.dumps({"people": ["P001"]}))
    monkeypatch.setattr(registry, "active", lambda: "v")
    monkeypatch.setattr(registry, "load", lambda _: ({"supported": []}, None))
    monkeypatch.setattr(ev, "scan", lambda root: [(tmp_path, dict(finished=True, performer="P001"), "correct")])
    ev.review(tmp_path)
    assert not (tmp_path / "review.json").exists()
