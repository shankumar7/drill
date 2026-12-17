import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.ml.pipeline import run, ROOT

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--epochs", type=int, default=30)
    args = parser.parse_args()
    root = args.root or ROOT / "footage" / ("Drill Footages/Dataset" if args.smoke else "Recordings")
    run(root, args.smoke, args.epochs)
