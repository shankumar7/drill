"""Two local replay cameras through LiveWorker, with no photos or display capture."""
from pathlib import Path
import sys
import subprocess
import time
from collections import Counter
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.workers import LiveWorker, get_estimator
from desktop.settings import Settings
from backend.drill.rules import Position
from backend.pose.estimators import BoxTracker


def bench(app, every):
    settings = Settings(lock_target=False, live_detect_every=every, use_tensorrt=False)
    estimator = get_estimator(settings)
    estimator(np.zeros((480, 640, 3), dtype=np.uint8))
    path = Path("data/footage/Drill Footages/Dataset/Savdhan/take_1")
    worker = LiveWorker({v: str(path / f"{v}.mp4") for v in ("front", "side")}, Position.SAVDHAN, 172, settings)
    timings, memory, results = [], [], []
    counts = Counter()
    original = BoxTracker.__call__

    def timed(tracker, frame):
        start = time.perf_counter()
        poses = original(tracker, frame)
        timings.append(1000*(time.perf_counter()-start))
        return poses

    def receive(batch):
        counts.update(batch.keys())
        worker.shown()

    worker.frames.connect(receive)
    worker.result.connect(lambda result: results.append(result) if result else None)
    worker.failed.connect(print)
    with patch.object(BoxTracker, "__call__", timed):
        worker.start()
        start = time.monotonic()
        try:
            while time.monotonic()-start < 12:
                app.processEvents()
                time.sleep(.002)
                if len(memory) < int(time.monotonic()-start):
                    memory.append(int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                    "--format=csv,noheader,nounits"]).strip()))
            duration = time.monotonic()-start
        finally:
            worker.stop()
            worker.wait()
    print(every, {v: round(n/duration, 2) for v, n in counts.items()},
          "pose median / p95 ms", np.percentile(timings, [50, 95]), "peak MiB", max(memory), "results", len(results))


if __name__ == "__main__":
    app = QCoreApplication([])
    for every in (4, 6):
        bench(app, every)
