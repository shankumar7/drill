import sqlite3

import pytest

from backend.drill.evaluator import Observation, evaluate
from backend.drill.rules import Position
from backend.store.db import Store
from tests.test_drill_rules import front, hold, profile


def test_cadets_crud_and_validation(tmp_path):
    store = Store(tmp_path / "drill.db")
    cid = store.add_cadet("Rahul Kumar", number="JC-1024", unit="2 Coy", height_cm=175)
    store.add_cadet("Amit Singh")
    assert [c.name for c in store.cadets()] == ["Amit Singh", "Rahul Kumar"]
    store.update_cadet(cid, height_cm=176, unit="3 Coy")
    assert store.cadet(cid).height_cm == 176 and store.cadet(cid).unit == "3 Coy"
    with pytest.raises(ValueError):
        store.add_cadet("  ")
    with pytest.raises(ValueError):
        store.add_cadet("Too Tall", height_cm=300)
    with pytest.raises(ValueError):
        store.update_cadet(cid, name="   ")
    with pytest.raises(ValueError):
        store.update_cadet(cid, height_cm=40)
    store.delete_cadet(cid)
    assert store.cadet(cid) is None


def test_results_round_trip(tmp_path):
    store = Store(tmp_path / "drill.db")
    cid = store.add_cadet("Rahul Kumar")
    session = store.start_session("take: Savdhan/take_1", instructor="Ustad")
    [result] = evaluate(hold(front(), profile()), Position.SAVDHAN)
    store.save_result(session, cid, result)
    [row] = store.results(cid)
    assert row["position"] == "savdhan" and row["passed"] and row["cadet_name"] == "Rahul Kumar"
    rules = {r["id"]: r for r in row["rules"]}
    assert rules["heels_together"]["status"] == "pass"
    assert rules["heels_together"]["ref"] == "LO 1.1.1 para 17"
    assert rules["fists_closed"]["status"] == "not_measurable"
    # deleting the cadet keeps the session record
    store.delete_cadet(cid)
    assert store.results()[0]["cadet_id"] is None


def test_import_legacy_skips_pins(tmp_path):
    legacy = tmp_path / "cadets.db"
    old = sqlite3.connect(legacy)
    old.execute("CREATE TABLE cadets (id INTEGER PRIMARY KEY, name TEXT, pin TEXT, image_base64 TEXT, unit TEXT, instructor TEXT)")
    old.execute("INSERT INTO cadets (name, pin, image_base64, unit) VALUES ('Old Cadet', '1234', 'data:image/png;base64,aGVsbG8=', 'A Coy')")
    old.commit()
    old.close()
    store = Store(tmp_path / "new.db")
    assert store.import_legacy(legacy) == 1
    assert store.import_legacy(legacy) == 0  # no duplicates
    cadet = store.cadets()[0]
    assert cadet.name == "Old Cadet" and cadet.unit == "A Coy" and cadet.photo == b"hello"
    columns = {r[1] for r in store.conn.execute("PRAGMA table_info(cadets)")}
    assert "pin" not in columns


def test_old_database_gets_verdict_column(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE results (id INTEGER PRIMARY KEY, session_id INTEGER, cadet_id INTEGER, position TEXT, score REAL,"
        " passed INTEGER, hold_start REAL, hold_end REAL, rules_json TEXT, created_at TEXT);"
        "CREATE TABLE sessions (id INTEGER PRIMARY KEY, started_at TEXT, instructor TEXT, source TEXT, notes TEXT);"
        "INSERT INTO sessions VALUES (1, '2026-01-01', NULL, 'x', NULL);"
        "INSERT INTO results VALUES (1, 1, NULL, 'savdhan', 90, 1, 0, 1, '[]', '2026-01-01');"
    )
    old.close()
    store = Store(path)
    assert store.results()[0]["verdict"] == "PASS"
