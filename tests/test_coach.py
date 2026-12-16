"""Coaching: drill cues from the measured checks, and the guard around the AI coach."""

import json

from backend.coach import ai_coaching, corrections, rule_coaching
from backend.coach.coach import facts
from backend.drill.evaluator import evaluate
from backend.drill.rules import Position
from backend.store.db import Store
from tests.test_drill_rules import front, hold, profile


def _faulty_savdhan():
    # heels apart and knees bent: two faults
    [result] = evaluate(hold(front(ankle_gap_cm=34.0), profile(knee_bend_cm=14.0)), Position.SAVDHAN)
    return result


def _perfect_savdhan():
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    return result


class FakeModel:
    name = "fake:1b"

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.messages = answer, error, None

    def chat_json(self, messages, schema):
        self.messages = messages
        if self.error:
            raise self.error
        return self.answer(messages) if callable(self.answer) else self.answer


def test_perfect_position_has_nothing_to_correct():
    coaching = rule_coaching(_perfect_savdhan())
    assert coaching.steps == []
    assert "Perfect" in coaching.summary
    assert "Heels together" in coaching.good
    assert "Eyes to the front" in coaching.instructor_checks  # cameras cannot judge it


def test_faults_become_ordered_drill_cues():
    result = _faulty_savdhan()
    fixes = corrections(result)
    ids = [c.rule_id for c in fixes]
    assert "heels_together" in ids
    assert all(c.status in ("fail", "marginal") for c in fixes)
    assert [c.status for c in fixes] == sorted((c.status for c in fixes), key=["fail", "marginal"].index)
    coaching = rule_coaching(result)
    heels = next(s for s in coaching.steps if "heels together" in s.lower())
    assert "target" in heels and "measured" in heels
    assert coaching.source == "drill cues"


def test_ai_answer_is_used_when_it_sticks_to_the_facts():
    result = _faulty_savdhan()
    n = len(corrections(result))

    def answer(messages):
        sheet = json.loads(messages[1]["content"])
        return {
            "summary": "Close the heels first.",
            "corrections": [f"{c['check']}: {c['cue']}" for c in sheet["corrections"]],
        }

    coaching = ai_coaching(result, FakeModel(answer))
    assert coaching.source.startswith("AI coach (fake:1b")
    assert coaching.summary.endswith("Close the heels first.")
    assert len(coaching.steps) == n
    assert all("measured" in s and "target" in s for s in coaching.steps)  # values come from the app
    assert coaching.good == rule_coaching(result).good  # "correct" never comes from the model
    assert coaching.verdict == result.verdict and coaching.score == result.score  # never changed


def test_ai_answer_with_invented_numbers_is_rejected():
    result = _faulty_savdhan()
    n = len(corrections(result))
    bad = {"summary": "Your score is really 97.", "corrections": ["Fix this fault right now please."] * n}
    coaching = ai_coaching(result, FakeModel(bad))
    assert coaching.source == "drill cues"
    assert "rejected" in coaching.note


def test_ai_answer_that_drops_corrections_is_rejected():
    result = _faulty_savdhan()
    bad = {"summary": "Good effort.", "corrections": []}
    coaching = ai_coaching(result, FakeModel(bad))
    assert coaching.source == "drill cues" and "rejected" in coaching.note


def test_ai_answer_with_the_wrong_side_is_rejected():
    result = _faulty_savdhan()
    fixes = corrections(result)
    steps = []
    for i, c in enumerate(fixes):
        text = f"Step {i}: correct the {c.title.lower()} at once, cadet"
        steps.append(text.replace("left", "right") if "left" in c.cue.lower() else text)
    coaching = ai_coaching(result, FakeModel({"summary": "Brace up.", "corrections": steps}))
    assert coaching.source == "drill cues" and "left side" in coaching.note


def test_offline_model_falls_back_to_drill_cues():
    coaching = ai_coaching(_faulty_savdhan(), FakeModel(error=ConnectionRefusedError("refused")))
    assert coaching.source == "drill cues"
    assert "unavailable" in coaching.note
    assert coaching.steps  # the cadet still gets the corrections


def test_model_only_sees_the_measured_facts():
    result = _faulty_savdhan()
    sheet = facts(result, rule_coaching(result))
    assert set(sheet) == {"position", "verdict", "corrections"}
    assert all({"n", "check", "cue", "too"} <= set(c) for c in sheet["corrections"])


def test_coaching_is_saved_with_the_result(tmp_path):
    store = Store(tmp_path / "drill.db")
    cid = store.add_cadet("Rahul Kumar")
    session = store.start_session("live")
    result = _faulty_savdhan()
    store.save_result(session, cid, result, coaching=rule_coaching(result).as_text())
    [row] = store.results(cid)
    assert "heels together" in row["coaching"].lower()


def test_ai_answer_with_duplicate_steps_is_rejected():
    result = _faulty_savdhan()
    n = len(corrections(result))
    same = {"summary": "Brace up.", "corrections": ["Keep both knees braced and straight now"] * n}
    coaching = ai_coaching(result, FakeModel(same))
    assert coaching.source == "drill cues" and "same instruction" in coaching.note


def test_translated_cue_tables_cover_every_cue_with_the_right_side():
    from backend.coach.coach import CUES, CUES_HINDI, CUES_HINGLISH

    left = {"Hindi": ("बायाँ", "बाएँ", "बाईं"), "Hinglish": ("Bayan", "bayan")}
    right = {"Hindi": ("दायाँ", "दाएँ", "दाईं"), "Hinglish": ("Dahina", "dahine", "Dahini", "dahini", "dahina")}
    for lang, table in (("Hindi", CUES_HINDI), ("Hinglish", CUES_HINGLISH)):
        assert set(table) == set(CUES), lang
        for rid, (high, low) in CUES.items():
            for en, tr in ((high, table[rid][0]), (low, table[rid][1])):
                assert bool(en) == bool(tr), (lang, rid)  # same directions translated
                if not tr:
                    continue
                if rid.startswith("left_"):
                    assert any(w in tr for w in left[lang]) and not any(w in tr for w in right[lang]), (lang, rid)
                if rid.startswith("right_"):
                    assert any(w in tr for w in right[lang]) and not any(w in tr for w in left[lang]), (lang, rid)


def test_hindi_and_hinglish_never_use_the_ai_model():
    result = _faulty_savdhan()
    model = FakeModel(error=AssertionError("must not be called"))
    for lang in ("Hindi", "Hinglish"):
        coaching = ai_coaching(result, model, lang)
        assert coaching.source == f"drill cues ({lang})" and not coaching.note
        assert len(coaching.steps) == len(corrections(result))
    assert model.messages is None
    hindi = rule_coaching(result, "Hindi")
    assert any("बायाँ घुटना" in s and "मापा" in s for s in hindi.steps)


def test_coach_server_starts_with_a_hidden_console_its_helpers_inherit(tmp_path, monkeypatch):
    import subprocess

    from backend.coach import local_model

    seen = {}

    def fake_popen(cmd, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(local_model.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(local_model, "PORTABLE_EXE", tmp_path / "ollama.exe")
    (tmp_path / "ollama.exe").write_bytes(b"")
    model = local_model.LocalModel("m", "http://127.0.0.1:11434")
    answers = iter([False, True])
    monkeypatch.setattr(model, "_running", lambda: next(answers, True))
    assert model.ensure_running()
    assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert not seen["creationflags"] & subprocess.DETACHED_PROCESS
    monkeypatch.setattr(local_model, "_started", None)
