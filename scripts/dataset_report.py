"""Report local collection gaps."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.ml.dataset import ROOT, report, scan

if __name__ == "__main__":
    print(report(list(scan(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "footage"))))
