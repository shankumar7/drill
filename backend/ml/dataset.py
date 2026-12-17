"""Shared recording vocabulary and inventory."""
import json
import re
from pathlib import Path

import cv2

from backend.drill.rules import RULES
from backend.drill import march

ROOT = Path(__file__).resolve().parents[2] / "data"
MODELS = ROOT / "models"
VIEWS = ("front", "side", "back", "corner")
FAULTS = {r.id: r.title for rules in RULES.values() for r in rules}
FAULTS.update({r.id: r.title for r in (march.CADENCE, march.CADENCE_SLOW, march.PACE_LENGTH,
                                       march.ARM_SWING, march.SLOW_ARMS)})
DRILLS = (
    "Savdhan", "Vishram", "Aaram_Se", "Samne_Salute", "Dayne_Salute", "Bayne_Salute", "Dayne_Mudh", "Bayne_Mudh",
    "Piche_Mudh", "Tezz_Chal", "Dheere_Chal", "Tham", "Samne_Ek_Kadam_Chal", "Khuli_Line_Chal", "Nikhat_Line_Chal",
    "Salute_And_Chal", "Tezz_Chal_And_Salute", "Chalte_Chalte_Dayne_Salute", "Chalte_Chalte_Bayne_Salute", "Visharjan",
)  # fmt: skip


def valid(meta):
    code = meta.get("performer", "")
    faults = meta.get("faults", [])
    label = meta.get("label", "unlabelled")
    return (isinstance(code, str) and (re.fullmatch(r"P[0-9]{3,8}", code) or
            (not code and label == "unlabelled")) and isinstance(faults, list)
            and all(isinstance(k, str) and k in FAULTS for k in faults)
            and label in ("correct", "incorrect", "unlabelled")
            and (not faults or label == "incorrect"))


def playable(video):
    cap = cv2.VideoCapture(str(video))
    try:
        return cap.isOpened() and cap.read()[0]
    finally:
        cap.release()


def scan(root):
    for path in sorted(root.rglob("take_*")):
        if not path.is_dir():
            continue
        file = path / "take.json"
        try:
            m = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
            views = [v for v in VIEWS if (path / f"{v}.mp4").exists()]
            if (not isinstance(m, dict) or not views or path.parent.name not in DRILLS
                    or m.get("drill", path.parent.name) != path.parent.name
                    or (file.exists() and m.get("finished") is not True)
                    or set(m.get("cameras", views)) != set(views)
                    or any(not playable(path / f"{v}.mp4") for v in views)):
                raise ValueError
            label = m.get("label", "unlabelled") if valid(m) else "unlabelled"
            yield path, m, label
        except (TypeError, OSError, ValueError, cv2.error):
            yield path, {}, "broken"


def report(rows):
    from backend.i18n import t
    lines = [t("Drill                          Good  Faulty  People  Unlabelled  Broken  Need +good/faulty/people")]
    for drill in DRILLS:
        group = [(m, s) for p, m, s in rows if p.parent.name == drill]
        a, b, u, bad = [sum(s == x for _, s in group) for x in ("correct", "incorrect", "unlabelled", "broken")]
        n = len({m["performer"] for m, s in group if s in ("correct", "incorrect")})
        lines.append(f"{drill:31} {a:3} {b:7} {n:7} {u:10} {bad:8}      {max(0,30-a)}/{max(0,30-b)}/{max(0,8-n)}")
    for path, m, state in rows:
        if state in ("broken", "unlabelled") or m.get("review"):
            lines.append(f"{t(state)} · {path}")
    return "\n".join(lines)
