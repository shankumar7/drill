# Windows review · 17 December 2026

Locations refer to the reviewed checkout after fixes. No physical USB camera, unplug test or Android handset was used. “Replay” means local files on the RTX 5070, “test” means synthetic inputs, loopback or injected errors. Findings marked inspection were identified by reading the code and lack physical reproduction.

| Severity | Location | Trigger and consequence | Resolution and commit | Verification |
|---|---|---|---|---|
| High | backend/drill/features.py:121 | Halpe heel hidden, ankle spacing silently used | Limit historical ankle proxy to models without heel landmarks. e9dcd20 | Failing synthetic test then pass |
| High | backend/drill/features.py:160 | One wrist far back hid the other at the seam | Use the less retracted wrist. e9dcd20 | Synthetic regression, replay |
| High | backend/drill/evaluator.py:240 | Samples with the same facing pooled across cameras, even if neither supplied four frames | Separate physical views, require support, choose by quality, weight median. e9dcd20 | Synthetic regression |
| Medium | backend/drill/evaluator.py:141 | Schema change inside a window raised a broadcasting error | Treat as discontinuity. b74d76b | Failing mixed schema test then pass |
| High | desktop/workers.py:113 | A late result behind a newer deque entry survived expiry, or the subject left | Filter by time and view, drop stale pending judgements, identify last result. aa68c07 | Synthetic out-of-order and departure test |
| Medium | backend/drill/take.py:168 | Recorder files lacked usable audio, corner ignored, unfinished recordings could be loaded | Use recorder clock, include corner and reject unfinished takes. ML comparisons restrict unaligned audio. e9dcd20, fafe765 | Inspection, replay of original clips |
| High | backend/media/encoder.py:99 | Dead ffmpeg and full queue could hang release | Bound sentinel wait, kill stalled process and flag failures. 953ed9e | Injected full queue |
| High | backend/media/recorder.py:135,276,314 | Metadata failure left cameras writing. Dropped frames or long stalls could appear finished. Sequential closes padded different durations | Roll back all starts, use a common stop time and parallel finalisation, preserve incomplete files, replace metadata atomically. 953ed9e, aa68c07 | Injected metadata failure, video stand-ins. No disk exhaustion |
| High | backend/media/recorder.py:160, desktop/pages/record.py:237 | Timed join could release a capture still in use. Disconnect waited on GUI | Reader owns release, retired background closer. 953ed9e, aa68c07 | Inspection, synthetic recording |
| High | backend/store/db.py:75 | Lock or permission failure mistaken for corruption | Restrict recovery to integrity failure or corruption codes. 75250a3 | Injected SQLite busy, migration and backup tests |
| Medium | desktop/settings.py:107 | Bad nested orientation, camera or resolution values survived load | Validate types and supported values. 75250a3 | Corrupt JSON values test |
| Medium | desktop/report.py:101 | Missing output folder still reported success | QSaveFile with checked commit and actionable UI error. 57e467f, aa68c07 | Missing folder regression and real PDF output |
| Medium | backend/phone/server.py:89 | Empty JPEG raised an OpenCV exception | Reject empty or undecodable input with 400. 75250a3 | Loopback, next request succeeds |
| Medium | backend/phone/server.py:171 | Wrong-code POST sometimes reset with WinError 10053 before 401 | Consume bounded body before reply. e284e8a | Repeated wrong codes on loopback |
| Medium | tests/conftest.py:5 | Shared pytest temp tree denied access to 39 fixtures | Unique ignored test directories. e1849f0 | Windows baseline 114 passed, 39 setup errors |
| High | desktop/startup.py:62, tests/test_i18n.py:135 | Startup joined optional coach. Forced test exit also timed out after splash, even with pose mocked | Defer coach, isolate window tests, wait for visible window, close normally and require exit code zero. e1849f0, 57e467f, aa68c07 | Reproduced 120 s timeout, isolated pass and real pythonw launch |
| High | desktop/threads.py:24,34 | Finished before signal hookup or queued cleanup during shutdown left stale workers. QCoreApplication first broke later QWidget tests | Recheck retirement, drain after wait, use QApplication in thread tests. e284e8a | Stale ModelWarmup observed, phone/thread tests pass in both orders |

## Remaining uncertainty

The earlier native end-of-pytest crash was not conclusively attributed. The observed timeout and application-type ordering failure are separate evidence. Shutdown now waits for actual thread completion, so a permanently blocked worker can still delay exit. A blocked camera reader can retain its device. Test disconnect, reconnect and close under load on the target hardware. Verify simultaneous identity crossings and calibration after rotation, mirroring and resolution changes on the actual mounts. Existing lock mutex, geometry guards, phone pairing limits and migration tests were retained. Android build and field usability at three metres remain unverified.

The reference collection has no independent fault labels. No tolerance was fitted. No promoted model or live model accuracy claim follows from this review.
