"""Draw the camera placement plan with exact distances: docs/camera_placement.svg

    python scripts/camera_plan.py [--hfov 70] [--camera-height 105] [--distance 450] [--zone 200]

All lengths are centimetres. Floor coordinates are those of the Calibration page: origin at
the front-right marker, x towards the cadet's left, y towards the rear.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

TALLEST = 190.0  # tallest cadet to fit in the picture
MARGIN = 25.0  # spare picture above the head and below the feet
FACE_CM = 15.0
IMAGE_W, IMAGE_H = 1280, 720


def plan(hfov: float = 70.0, camera_height: float = 105.0, distance: float = 450.0, zone: float = 200.0) -> dict:
    half_h = math.radians(hfov) / 2
    focal = (IMAGE_W / 2) / math.tan(half_h)  # pixels
    half_v = math.atan((IMAGE_H / 2) / focal)
    need = max(camera_height + MARGIN, TALLEST - camera_height + MARGIN)
    nearest = need / math.tan(half_v)  # a standing person fits head-to-foot from this far
    centre = (zone / 2, zone / 2)
    diag = distance / math.sqrt(2)
    cameras = {
        "front": (centre[0], centre[1] - distance),
        "side": (centre[0] - distance, centre[1]),  # on the cadet's right
        "back": (centre[0], centre[1] + distance),
        "corner": (centre[0] + diag, centre[1] - diag),  # front-left diagonal
    }
    marks = {"FR": (0.0, 0.0), "FL": (zone, 0.0), "RL": (zone, zone), "RR": (0.0, zone)}
    tapes = {name: {m: math.dist(pos, p) for m, p in marks.items()} for name, pos in cameras.items()}
    return {
        "hfov": hfov, "vfov": math.degrees(2 * half_v), "focal": focal, "height": camera_height, "distance": distance, "zone": zone,
        "need_distance": nearest + zone / 2, "nearest_floor": camera_height / math.tan(half_v),
        "person_px": focal * 172 / distance, "face_px": focal * FACE_CM / distance,
        "face_px_far": focal * FACE_CM / (distance + zone / 2), "cm_per_3px": 3 * distance / focal,
        "cameras": cameras, "marks": marks, "tapes": tapes,
    }  # fmt: skip


def _text(x, y, s, size=15, anchor="middle", colour="#1f2a14", bold=False):
    weight = ' font-weight="bold"' if bold else ""
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{colour}"{weight}>{s}</text>'


def _line(x1, y1, x2, y2, colour="#55643a", width=2, dash=""):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{colour}" stroke-width="{width}"{d}/>'


def svg(p: dict) -> str:
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="1500" viewBox="0 0 1200 1500" font-family="Segoe UI, Arial">',
           '<rect width="1200" height="1500" fill="#ffffff"/>']  # fmt: skip
    out.append(_text(600, 36, "Camera placement plan (top view) - all distances in cm", 24, bold=True))
    s = min(0.75, 340 / p["distance"])
    cx, cy = 600, 430
    zx, zy = p["zone"] / 2, p["zone"] / 2

    def pt(x, y):  # floor -> drawing: front at the bottom, the cadet's right on the left
        return cx + (x - zx) * s, cy - (y - zy) * s

    half = p["zone"] / 2 * s
    out.append(f'<rect x="{cx - half:.1f}" y="{cy - half:.1f}" width="{2 * half:.1f}" height="{2 * half:.1f}" fill="#eef2e3" stroke="#55643a" stroke-width="2"/>')
    for name, (mx, my) in p["marks"].items():
        x, y = pt(mx, my)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="#c0601a"/>')
        out.append(_text(x + (-18 if x < cx else 18), y + 5, name, 14, bold=True))
    out.append(f'<circle cx="{cx}" cy="{cy}" r="13" fill="#2f3b1c"/>')
    out.append(_line(cx, cy + 13, cx, cy + 45, "#2f3b1c", 4) + f'<path d="M{cx - 7} {cy + 40} L{cx} {cy + 54} L{cx + 7} {cy + 40}Z" fill="#2f3b1c"/>')
    out.append(_text(cx, cy - 22, "cadet (faces the front camera)", 13))
    out.append(_text(cx, cy + half + 20, f"calibration square {p['zone']:.0f} x {p['zone']:.0f}", 13))
    colours = {"front": "#1d6fb8", "side": "#8a3fb0", "back": "#b23b3b", "corner": "#2e8b57"}
    half_h = math.radians(p["hfov"]) / 2
    for name, (mx, my) in p["cameras"].items():
        x, y = pt(mx, my)
        aim = math.atan2(cy - y, cx - x)
        reach = p["distance"] * s
        a, b = aim - half_h, aim + half_h
        out.append(f'<path d="M{x:.1f} {y:.1f} L{x + reach * math.cos(a):.1f} {y + reach * math.sin(a):.1f} '
                   f'L{x + reach * math.cos(b):.1f} {y + reach * math.sin(b):.1f}Z" fill="{colours[name]}" opacity="0.07"/>')
        out.append(_line(x, y, cx, cy, colours[name], 2, "7 5"))
        out.append(f'<rect x="{x - 14:.1f}" y="{y - 11:.1f}" width="28" height="22" rx="4" fill="{colours[name]}"/>')
        dy = 34 if y > cy else -20
        out.append(_text(x, y + dy, f"{name.upper()}  ({mx:.0f}, {my:.0f})", 15, colour=colours[name], bold=True))
        out.append(_text((x + cx) / 2, (y + cy) / 2 - 6, f"{p['distance']:.0f}", 14, colour=colours[name], bold=True))

    top = 850
    out.append(_text(600, top, "Tape-measure each camera from two floor markers (measure along the floor, below the lens)", 18, bold=True))
    pairs = {"front": ("FR", "FL"), "side": ("FR", "RR"), "back": ("RR", "RL"), "corner": ("FL", "FR")}
    for i, (name, (a, b)) in enumerate(pairs.items()):
        t = p["tapes"][name]
        out.append(_text(600, top + 32 + i * 26, f"{name.upper():7s}:  {t[a]:.1f} cm from {a}   and   {t[b]:.1f} cm from {b}", 17, colour=colours[name]))

    # side view
    top = 1010
    out.append(_text(600, top, "Side view: level camera, lens centre at "
                     f"{p['height']:.0f} cm, {p['distance']:.0f} cm from the cadet", 18, bold=True))
    k = min(1.0, 700 / p["distance"])
    floor, camx = 1290, 180
    person = camx + p["distance"] * k
    lens = floor - p["height"] * k
    half_v = math.radians(p["vfov"]) / 2
    reach = (p["distance"] + 80) * k
    out.append(_line(80, floor, 1120, floor, "#1f2a14", 3))
    slope = math.tan(half_v)
    for sign, room in ((-1, lens - top - 20), (1, floor - lens)):  # the rays stop at the floor / the heading
        run = min(reach, room / slope)
        out.append(_line(camx, lens, camx + run, lens + sign * run * slope, "#1d6fb8", 1.5, "6 4"))
    out.append(_line(camx, lens, camx + reach, lens, "#999999", 1, "2 4"))
    out.append(_line(camx, floor, camx, lens, "#1d6fb8", 5) + f'<rect x="{camx - 22}" y="{lens - 12:.1f}" width="36" height="24" rx="4" fill="#1d6fb8"/>')
    head = floor - 172 * k
    out.append(_line(person, floor, person, head + 24 * k, "#2f3b1c", 7) + f'<circle cx="{person:.1f}" cy="{head + 12 * k:.1f}" r="{12 * k:.1f}" fill="#2f3b1c"/>')
    out.append(_text(camx - 40, (floor + lens) / 2, f"{p['height']:.0f}", 16, bold=True))
    out.append(_text(person + 55, (floor + head) / 2, "cadet 172", 15))
    out.append(_text((camx + person) / 2, floor + 24, f"{p['distance']:.0f} cm", 16, bold=True))
    out.append(_text(camx + 120, lens - 8, f"horizontal line = picture centre (vertical view {p['vfov']:.1f} deg)", 13, "start"))

    f, h, d = p["focal"], p["height"], p["distance"]
    foot_row, head_row = IMAGE_H / 2 + f * h / d, IMAGE_H / 2 - f * (172 - h) / d
    lines = [
        f"Focal length f = (1280/2) / tan({p['hfov']:.0f}/2) = {f:.0f} px.   Vertical view = 2 atan(360 / f) = {p['vfov']:.1f} deg.",
        f"Minimum distance to fit a {TALLEST:.0f} cm cadet with {MARGIN:.0f} cm spare anywhere in the square = {p['need_distance']:.0f} cm (plan uses {d:.0f}).",
        f"Feet row = 360 + f x {h:.0f} / {d:.0f} = {foot_row:.1f}      Head row = 360 - f x (172 - {h:.0f}) / {d:.0f} = {head_row:.1f}",
        f"Height = camera height x (feet - head) / (feet - 360) = {h:.0f} x ({foot_row:.1f} - {head_row:.1f}) / ({foot_row:.1f} - 360) = "
        f"{h * (foot_row - head_row) / (foot_row - IMAGE_H / 2):.1f} cm",
        f"A cadet is {p['person_px']:.0f} px tall; face {p['face_px']:.0f} px ({p['face_px_far']:.0f} px at the far edge; recognition needs 20).",
        f"3 px of error in the head point changes the height by {p['cm_per_3px']:.1f} cm; four cameras are combined by their median.",
    ]
    for i, line in enumerate(lines):
        out.append(_text(100, 1350 + i * 24, line, 15, "start"))
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hfov", type=float, default=70.0)
    ap.add_argument("--camera-height", type=float, default=105.0)
    ap.add_argument("--distance", type=float, default=450.0)
    ap.add_argument("--zone", type=float, default=200.0)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "docs" / "camera_placement.svg"))
    a = ap.parse_args()
    p = plan(a.hfov, a.camera_height, a.distance, a.zone)
    Path(a.out).write_text(svg(p), encoding="utf-8")
    if p["distance"] < p["need_distance"]:
        print(f"WARNING: move the cameras back to at least {p['need_distance']:.0f} cm for this lens")
    for hfov in (60, 70, 78, 90):
        q = plan(hfov, a.camera_height, a.distance, a.zone)
        print(f"lens {hfov} deg: minimum distance {q['need_distance']:.0f} cm")
    for name, t in p["tapes"].items():
        print(name, "at", tuple(round(v) for v in p["cameras"][name]), {m: round(v, 1) for m, v in t.items()})
    print("written", a.out)


if __name__ == "__main__":
    main()
