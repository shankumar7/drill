"""Inventory of the drill footage dataset (Stage 0).

Expected layout (as shared on Google Drive):

    <root>/Dataset/<Drill_Name>/<take_N>/{front,side,back}.mp4 + keypoints.json
    <root>/<drill>_synced_output.mp4

For every take it reports which camera views exist, resolution, fps, duration,
how far apart the views' durations are (a sign they are not synchronised), and
how many frames have keypoints for each view. Writes a Markdown table.

    python scripts/inventory_footage.py "data/footage/Drill Footages" -o data/footage/INVENTORY.md
"""

import argparse
import json
from pathlib import Path

import cv2

VIEWS = ("front", "side", "back")


def video_info(path: Path) -> dict | None:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    info = {
        "w": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "h": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fps": fps,
        "frames": frames,
        "seconds": frames / fps if fps else 0.0,
    }
    cap.release()
    return info


def keypoint_info(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    frames = data.get("frames", {})
    per_view = {v: 0 for v in VIEWS}
    confident = {v: 0 for v in VIEWS}
    for entry in frames.values():
        for view in VIEWS:
            kps = entry.get(view)
            if kps:
                per_view[view] += 1
                # ankles (15, 16) visible with conf > 0.5: feet are measurable
                if len(kps) >= 17 and min(kps[15]["conf"], kps[16]["conf"]) > 0.5:
                    confident[view] += 1
    frame_ids = sorted(int(k) for k in frames)
    step = frame_ids[1] - frame_ids[0] if len(frame_ids) > 1 else 0
    return {"entries": len(frames), "step": step, "per_view": per_view, "ankles_ok": confident, "fps": data.get("fps")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()

    rows = []
    for take in sorted((args.root / "Dataset").glob("*/take_*")):
        drill = take.parent.name
        views = {v: video_info(take / f"{v}.mp4") for v in VIEWS if (take / f"{v}.mp4").exists()}
        kp = keypoint_info(take / "keypoints.json") if (take / "keypoints.json").exists() else None
        durations = [i["seconds"] for i in views.values() if i]
        spread = max(durations) - min(durations) if len(durations) > 1 else 0.0
        rows.append((drill, take.name, views, kp, spread))

    lines = [
        "# Footage inventory",
        "",
        "| Drill | Take | Views | Resolution | FPS | Duration (s) front/side/back | Duration spread (s) | Keypoint frames (every Nth) | Frames with both ankles confident front/side/back |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for drill, take, views, kp, spread in rows:
        res = sorted({f"{i['w']}x{i['h']}" for i in views.values() if i})
        fps = sorted({round(i["fps"]) for i in views.values() if i})
        dur = "/".join(f"{views[v]['seconds']:.1f}" if views.get(v) else "-" for v in VIEWS)
        kp_txt = f"{kp['entries']} (every {kp['step']})" if kp else "none"
        ankles = "/".join(str(kp["ankles_ok"][v]) if kp else "-" for v in VIEWS)
        lines.append(
            f"| {drill} | {take} | {', '.join(views) or 'none'} | {', '.join(res)} | {', '.join(map(str, fps))} "
            f"| {dur} | {spread:.1f} | {kp_txt} | {ankles} |"
        )

    synced = sorted(args.root.glob("*_synced_output.mp4"))
    lines += ["", "## Synced output videos", "", "| File | Resolution | FPS | Duration (s) |", "|---|---|---|---|"]
    for path in synced:
        i = video_info(path)
        if i:
            lines.append(f"| {path.name} | {i['w']}x{i['h']} | {round(i['fps'])} | {i['seconds']:.1f} |")

    n_views = sum(len(r[2]) for r in rows)
    lines += [
        "",
        f"**Totals:** {len({r[0] for r in rows})} drills, {len(rows)} takes, {n_views} camera views, {len(synced)} synced videos.",
    ]
    text = "\n".join(lines) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
