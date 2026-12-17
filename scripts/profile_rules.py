"""Median scoring time for the same cached real two-view window."""
import sys
import time
from pathlib import Path

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.ml.pipeline import ROOT, CachedPose, PoseCache, load_take
from backend.drill.evaluator import judge_window

if __name__ == "__main__":
    take = load_take(ROOT / "footage/Drill Footages/Dataset/Savdhan/take_1",
                     CachedPose(), PoseCache(ROOT / "app/cache/pose"))
    times = []
    for i in range(12):
        start = time.perf_counter()
        result = judge_window(take.observations, take.expected, 172, 120)
        times.append((time.perf_counter()-start)*1000)
    print(len(take.observations), result.verdict, result.score, np.median(times[2:]))
