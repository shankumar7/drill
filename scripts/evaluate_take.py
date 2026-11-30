"""Evaluate recorded takes from the command line.

    python scripts/evaluate_take.py "data/footage/Drill Footages/Dataset/Savdhan/take_1"
    python scripts/evaluate_take.py "data/footage/Drill Footages/Dataset" --all

The expected position comes from the drill folder name (Savdhan, Vishram, ...);
use --position to override.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.drill.evaluator import evaluate, main_result  # noqa: E402
from backend.drill.rules import Position  # noqa: E402
from backend.drill.take import EXPECTED_POSITION, load_take  # noqa: E402
from backend.pose.estimators import PoseCache, create_estimator  # noqa: E402
from desktop.settings import data_dir  # noqa: E402

SUMMARY: list[str] = []

ICON = {"pass": "PASS", "marginal": "MARG", "fail": "FAIL", "not_evaluable": " -- ", "not_measurable": "INST"}


def report(take_dir: Path, estimator, cache, position: Position | None, height: float) -> None:
    take = load_take(take_dir, estimator, cache)
    expected = position or take.expected
    offsets = ", ".join(f"{v} {o:+.2f}s" for v, o in take.offsets.items())
    print(f"\n### {take_dir.parent.name}/{take_dir.name}  (views: {offsets})")
    results = evaluate(take.observations, expected, height)
    if not results:
        print("  no held position found")
        return
    best = main_result(results, expected)
    detected = best.detected.value if best.detected else "?"
    if expected and best.detected and best.detected != expected and not (expected == Position.AARAM_SE and best.detected == Position.VISHRAM):
        print(f"  WARNING: commanded {expected.value}, but the cadet appears to be in {detected}")
    SUMMARY.append(
        f"{take_dir.parent.name + '/' + take_dir.name:40} {detected:12} "
        f"{'–' if best.score is None else f'{best.score:5.1f}'}  {best.verdict:15} "
        f"fails: {', '.join(r.rule.id for r in best.rules if r.status == 'fail') or '-'}"
    )
    print(
        f"  {best.title}: hold {best.hold.start:.1f}-{best.hold.end:.1f}s, looks like {detected}, "
        f"score {'–' if best.score is None else f'{best.score:.0f}'} -> {best.verdict}"
    )
    for r in best.rules:
        print(f"    [{ICON[r.status]}] {r.rule.title:42} {r.message}  ({r.rule.ref})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path)
    parser.add_argument("--all", action="store_true", help="evaluate every take of every known position under path")
    parser.add_argument("--position", choices=[p.value for p in Position])
    parser.add_argument("--height", type=float, default=172.0, help="cadet height in cm (sets the scale)")
    parser.add_argument("--model", default="auto", help="auto | rtmpose | yolo")
    parser.add_argument("--weights", default="yolo11m-pose.pt")
    parser.add_argument("--mode", default="balanced", help="RTMPose size: lightweight | balanced | performance")
    args = parser.parse_args()

    estimator = create_estimator(args.model, weights=args.weights, mode=args.mode)
    cache = PoseCache(data_dir() / "cache" / "pose")  # shared with the app
    position = Position(args.position) if args.position else None
    if args.all:
        takes = sorted(t for t in args.path.glob("*/take_*") if t.parent.name.lower() in EXPECTED_POSITION)
    else:
        takes = [args.path]
    for take in takes:
        report(take, estimator, cache, position, args.height)
    if len(takes) > 1:
        print(f"\n## Summary ({estimator.name})")
        print("\n".join(SUMMARY))


if __name__ == "__main__":
    main()
