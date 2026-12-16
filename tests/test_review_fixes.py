"""Regression tests for the findings in agent_handoff/conversation.md."""

import threading

import numpy as np
import pytest

from backend.coach import coach
from backend.coach.local_model import LocalModel, is_local
from backend.drill.evaluator import evaluate
from backend.drill.rules import Position
from backend.pose.estimators import PoseCache
from tests.test_drill_rules import front, hold, profile


def test_coach_address_must_be_on_this_pc():
    assert is_local("http://127.0.0.1:11434") and is_local("http://localhost:11434") and is_local("http://[::1]:1")
    for url in ("http://192.168.1.5:11434", "https://ollama.example.com", "http://127.0.0.1.evil.test", "ftp://localhost", "nonsense"):
        assert not is_local(url)
        with pytest.raises(ValueError):
            LocalModel("m", url)._request("/api/tags")


def test_pose_cache_treats_damage_as_missing_and_notices_a_changed_video(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(bytes(3 << 20))
    cache = PoseCache(tmp_path / "cache")
    cache.save(video, "est", "halpe26", {})
    assert cache.load(video, "est") == {}
    first = cache._key(video, "est")
    data = bytearray(3 << 20)
    data[-1] = 1  # same size, same first MB
    video.write_bytes(bytes(data))
    assert cache._key(video, "est") != first
    cache._key(video, "est").write_text("{ half a fi")
    assert cache.load(video, "est") is None


def test_coach_answer_guards():
    sheet = {"verdict": "NEEDS WORK", "corrections": [
        {"n": 1, "cue": "Bring the heels together until they touch.", "check": "Heels together"}]}
    good = {"summary": "Fix the heels first.", "corrections": ["1. Bring both heels together until they touch."]}
    assert coach.check_answer(good, sheet) == ""
    assert "number" in coach.check_answer({**good, "corrections": ["Move your heels in by 5 cm now."]}, sheet)
    assert "not about" in coach.check_answer({**good, "corrections": ["Keep steady and await the next command."]}, sheet)
    assert "praises" in coach.check_answer({**good, "summary": "The cadet passed."}, sheet)


def test_incomplete_is_not_called_perfect():
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    fake = type("R", (), {})()
    fake.__dict__.update(title=result.title, score=90.0, verdict="INCOMPLETE", detected=None, rules=[])
    assert "Perfect" not in coach.rule_coaching(fake).summary


def test_a_camera_turned_on_its_side_keeps_its_focal_length():
    from backend.calibration.height import intrinsics

    upright, turned = intrinsics(1280, 720, 70.0), intrinsics(720, 1280, 70.0, rotation=90)
    assert np.isclose(upright[0, 0], turned[0, 0])
    assert turned[0, 2] == 360 and turned[1, 2] == 640


def test_a_stuck_camera_is_not_reopened():
    from backend.media.sources import LiveCameraSource

    release = threading.Event()
    stuck = threading.Thread(target=release.wait, daemon=True)
    stuck.start()
    LiveCameraSource._STUCK["7"] = stuck
    try:
        with pytest.raises(RuntimeError, match="still held"):
            LiveCameraSource(7, "front")
    finally:
        release.set()
        LiveCameraSource._STUCK.pop("7")
