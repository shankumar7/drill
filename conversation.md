# Review Findings

Review of the Windows drill evaluation app. Source files were not changed. Private `data/app` and `data/footage` contents were not accessed.

## Findings (highest severity first)

1. **High — Identity lock shared state can race between camera threads.** `desktop/workers.py:248-252` calls `TargetLock.select()` concurrently from the separate camera workers. `backend/identity/lock.py:204-257` reads and mutates shared galleries and lock state, while its mutex covers only some operations rather than the whole selection transition. When camera results arrive at the same time during enrollment, verification, or learning, state changes may interleave, causing inconsistent identity choices or exceptions. A wrong choice could feed another person's pose into scoring. **Confidence:** source inspection; not reproduced. **Suggested fix:** serialize identity selection or guard the full shared-state transition.

2. **High — Calibration does not record image dimensions or orientation.** `backend/calibration/ground_plane.py:33-45` saves only a homography; calibration and live capture do not request a fixed size. `backend/calibration/height.py:25-27, 112-116` derives intrinsics from current frame dimensions while reusing that homography. If live resolution differs from calibration, or rotation/mirroring differs, floor coordinates and height can be wrong, affecting identity matching and height accuracy. **Confidence:** source inspection; hardware accuracy not measured. **Suggested fix:** persist and validate dimensions/orientation, normalize live frames or require recalibration, and apply live orientation when calibrating from files.

3. **Medium — Camera read failures are silently retried.** `backend/media/sources.py:107-129` sleeps and retries on failed reads without reporting an offline camera. If a camera is unplugged or stops delivering frames, the UI does not identify the failed view; prior observations can remain in the six-second scoring window, and later results may lose evidence without explaining why. **Confidence:** source inspection; unplug behavior not exercised. **Suggested fix:** track repeated read failures and surface per-camera health to the UI and scoring result.

4. **Medium — Camera capture may be released while its reader is still active.** `backend/media/sources.py:137-140` joins the capture thread for one second, then releases the capture even if the thread remains in `read()`. A blocked backend read during stop/disconnect may outlive close or race with release, potentially preventing a clean restart. **Confidence:** source inspection; not reproduced with hardware. **Suggested fix:** use bounded read timeouts or a shutdown sequence that ensures the capture is not released while in use.

## Test run

Requested command: `backend\\venv\\Scripts\\python.exe -m pytest -q`

Result: **82 passed, 19 errors**. The errors occurred during pytest temporary-directory setup because Windows denied access to `C:\\Users\\ADMIN\\AppData\\Local\\Temp\\pytest-of-ADMIN` (`PermissionError: [WinError 5]`). These setup errors do not establish app test failures, but a clean run of all 101 tests could not be confirmed. Pytest also could not create its `.pytest_cache` files due to access denial.

## Not verified

RTX 5070/CUDA/TensorRT runtime; physical USB camera unplug/replug or long-duration operation; measured height accuracy on real cameras; reproduction of identity-lock race; and Qt shutdown with blocked camera/model threads.
