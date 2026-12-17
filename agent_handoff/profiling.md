# Local replay profile · RTX 5070

Windows, balanced RTMPose Halpe-26, ONNX Runtime CUDA, TensorRT disabled for comparison. Run scripts/profile_live.py with the project interpreter. Both Savdhan take 1 files loop at recorded speed through LiveWorker with capture, box tracking, pose, One-Euro display smoothing, raw observations, process-based scoring and Qt frame delivery. No enrolled photos, identity verification, physical camera latency or screen painting. Each run is 12 seconds after model warmup. GPU memory is peak whole-device use sampled each second with nvidia-smi, including other processes.

| Detection interval | Front fps | Side fps | Pose median ms | Pose p95 ms | GPU MiB | Results |
|---|---:|---:|---:|---:|---:|---:|
| Existing 4 | 27.76 | 28.68 | 10.08 | 18.47 | 2378 | 18 |
| Trial 6 | 27.89 | 28.72 | 9.94 | 17.69 | 2385 | 20 |

This trial does not establish a meaningful improvement. Retained interval 4. Tracker timing includes synchronous detection but background detection can overlap. Production TensorRT performance was not measured.

## Accepted change

scripts/profile_rules.py times the scoring stage separately on 346 cached real observations. Two warmups, then median of ten calls. Vectorised smoothing and a direct linear 85th percentile reduced median time from **58.45 ms to 42.37 ms** (27.5%). Both reported PASS 96.45. This is a scoring-stage improvement only. The live interval trial above preceded this change. No extrapolation to camera throughput.
