"""SQLite storage for cadets, evaluation sessions and results.

The app is operated by the instructor; cadets do not log in, so no PINs or
passwords are stored. One database file per installation, in the user's
application-data folder (never in the git repository).
"""

from __future__ import annotations

import base64
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cadets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    number      TEXT,               -- army / cadet number
    unit        TEXT,
    height_cm   REAL NOT NULL DEFAULT 172,
    photo       BLOB,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    instructor  TEXT,
    source      TEXT,               -- take folder or "live"
    notes       TEXT
);
CREATE TABLE IF NOT EXISTS results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    cadet_id    INTEGER REFERENCES cadets(id) ON DELETE SET NULL,
    position    TEXT NOT NULL,
    score       REAL,
    passed      INTEGER NOT NULL,
    verdict     TEXT,               -- PASS / NEEDS WORK / WRONG POSITION / INCOMPLETE / NOT EVALUABLE
    hold_start  REAL,
    hold_end    REAL,
    rules_json  TEXT NOT NULL,      -- per-rule status, value, target, view, ref
    created_at  TEXT NOT NULL,
    coaching    TEXT                -- corrections given to the cadet (drill cues or AI coach)
);
CREATE INDEX IF NOT EXISTS results_by_cadet ON results(cadet_id, created_at);
"""


@dataclass
class Cadet:
    id: int
    name: str
    number: str | None
    unit: str | None
    height_cm: float
    photo: bytes | None = None


def snapshot(source: str | Path, target: str | Path) -> None:
    """A consistent copy of a database, safe while the app has it open (SQLite's backup API)."""
    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def open_store(path: str | Path, keep_backups: int = 7) -> tuple["Store", str | None]:
    """Open the database; never fail to start because of it.

    A damaged file is moved aside (never deleted) and a fresh database is started; the warning says
    where the old one is. A healthy database is copied to ``backups/`` once a day, keeping the last few.
    Returns (store, warning or None)."""
    path = Path(path)
    warning = None
    if path.exists():
        try:
            check = sqlite3.connect(path)
            try:
                ok = check.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            finally:
                check.close()
        except sqlite3.DatabaseError as exc:
            # Busy, permission and disk errors are not evidence of corruption.
            if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                raise
            ok = False
        if not ok:
            aside = path.with_name(f"{path.stem}.damaged-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}")
            path.replace(aside)
            warning = f"The database was damaged. It was kept as {aside.name} and a new one started; restore from backups\\ if needed."
        else:
            folder = path.parent / "backups"
            copy = folder / f"{path.stem}-{datetime.now():%Y%m%d}{path.suffix}"
            try:
                if not copy.exists():
                    folder.mkdir(exist_ok=True)
                    snapshot(path, copy)
                    for old in sorted(folder.glob(f"{path.stem}-*{path.suffix}"))[:-keep_backups]:
                        old.unlink()
            except (OSError, sqlite3.Error):
                pass  # a missing backup must not stop the app
    return Store(path), warning


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(results)")}
        if "verdict" not in columns:  # databases created before verdicts existed
            self.conn.execute("ALTER TABLE results ADD COLUMN verdict TEXT")
        if "coaching" not in columns:
            self.conn.execute("ALTER TABLE results ADD COLUMN coaching TEXT")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------------ cadets

    def add_cadet(self, name: str, number: str | None = None, unit: str | None = None, height_cm: float = 172.0, photo: bytes | None = None) -> int:
        if not name.strip():
            raise ValueError("Cadet name is required")
        if not 120 <= height_cm <= 220:
            raise ValueError("Height must be between 120 and 220 cm")
        cur = self.conn.execute(
            "INSERT INTO cadets (name, number, unit, height_cm, photo, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), number, unit, height_cm, photo, _now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_cadet(self, cadet_id: int, **fields) -> None:
        allowed = {"name", "number", "unit", "height_cm", "photo"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if "name" in fields:
            if not str(fields["name"]).strip():
                raise ValueError("Cadet name is required")
            fields["name"] = str(fields["name"]).strip()
        if "height_cm" in fields and not 120 <= fields["height_cm"] <= 220:
            raise ValueError("Height must be between 120 and 220 cm")
        if not fields:
            return
        assignments = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE cadets SET {assignments} WHERE id = ?", (*fields.values(), cadet_id))
        self.conn.commit()

    def delete_cadet(self, cadet_id: int) -> None:
        self.conn.execute("DELETE FROM cadets WHERE id = ?", (cadet_id,))
        self.conn.commit()

    def cadets(self) -> list[Cadet]:
        rows = self.conn.execute("SELECT * FROM cadets ORDER BY name COLLATE NOCASE").fetchall()
        return [Cadet(r["id"], r["name"], r["number"], r["unit"], r["height_cm"], r["photo"]) for r in rows]

    def cadet(self, cadet_id: int) -> Cadet | None:
        r = self.conn.execute("SELECT * FROM cadets WHERE id = ?", (cadet_id,)).fetchone()
        return Cadet(r["id"], r["name"], r["number"], r["unit"], r["height_cm"], r["photo"]) if r else None

    # ---------------------------------------------------------------- sessions

    def start_session(self, source: str, instructor: str | None = None, notes: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions (started_at, instructor, source, notes) VALUES (?, ?, ?, ?)",
            (_now(), instructor, source, notes),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def save_result(self, session_id: int, cadet_id: int | None, result, coaching: str | None = None) -> int:
        """Store a backend.drill.evaluator.PositionResult."""
        rules = [
            {
                "id": r.rule.id,
                "title": r.rule.title,
                "ref": r.rule.ref,
                "status": r.status,
                "score": r.score,
                "value": r.value,
                "unit": r.rule.unit,
                "target": r.rule.target_text() if r.rule.measurable else None,
                "view": r.view,
            }
            for r in result.rules
        ]
        cur = self.conn.execute(
            "INSERT INTO results (session_id, cadet_id, position, score, passed, verdict, hold_start, hold_end, rules_json, created_at, coaching)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id, cadet_id, result.position.value, result.score, int(result.passed), result.verdict,
                result.hold.start, result.hold.end, json.dumps(rules), _now(), coaching,
            ),
        )  # fmt: skip
        self.conn.commit()
        return int(cur.lastrowid)

    def results(self, cadet_id: int | None = None) -> list[dict]:
        sql = (
            "SELECT r.*, c.name AS cadet_name, s.source, s.instructor FROM results r "
            "LEFT JOIN cadets c ON c.id = r.cadet_id JOIN sessions s ON s.id = r.session_id"
        )
        args: tuple = ()
        if cadet_id is not None:
            sql += " WHERE r.cadet_id = ?"
            args = (cadet_id,)
        rows = self.conn.execute(sql + " ORDER BY r.created_at DESC, r.id DESC", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["rules"] = json.loads(d.pop("rules_json"))
            d["passed"] = bool(d["passed"])
            d["verdict"] = d.get("verdict") or ("PASS" if d["passed"] else "NEEDS WORK")
            out.append(d)
        return out

    # ------------------------------------------------------------------ legacy

    def import_legacy(self, legacy_db: str | Path) -> int:
        """Import cadets from the old app's cadets.db (names, units, photos).

        PINs are deliberately not imported.
        """
        old = sqlite3.connect(legacy_db)
        old.row_factory = sqlite3.Row
        cols = {r[1] for r in old.execute("PRAGMA table_info(cadets)")}
        existing = {c.name.lower() for c in self.cadets()}
        count = 0
        for row in old.execute("SELECT * FROM cadets"):
            name = row["name"]
            if not name or name.lower() in existing:
                continue
            photo = None
            if "image_base64" in cols and row["image_base64"]:
                data = row["image_base64"].split(",", 1)[-1]
                try:
                    photo = base64.b64decode(data)
                except ValueError:
                    photo = None
            self.add_cadet(name, unit=row["unit"] if "unit" in cols else None, photo=photo)
            count += 1
        old.close()
        return count
