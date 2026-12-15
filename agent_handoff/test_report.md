# Review Report

## Scope

Read-only review of the Windows PySide6 drill evaluation app. Focus areas included live camera threading and identity lock, frame/calibration geometry, camera disconnect/stop behavior, scoring evidence handling, and Qt thread lifecycle. Private `data/app` and `data/footage` contents were not accessed. No application source files were changed.

## Findings

### 1. High: Identity lock state is accessed concurrently by camera workers

**Files:** `desktop/workers.py:248-252`; `backend/identity/lock.py:204-257`

Each camera's pose task calls `TargetLock.select()` from its own worker thread. The lock contains shared state across cameras, including enrollment state, identity galleries, and per-view state. Its mutex protects only selected operations (such as `_state()` and `_learn()`); it does not serialize a complete `select()` operation or protect all reads and writes.

**Trigger:** Two camera pose tasks finish at nearly the same time while enrollment, verification, or gallery learning is occurring. Reads and writes can interleave. This can produce inconsistent identity choices or exceptions; an incorrect choice could add another person's pose to scoring history.

**Confidence:** Source-inspection finding; not reproduced at runtime.

**Suggested fix:** Serialize calls that mutate/read shared lock state, for example by routing identity selection through one worker, or guard the complete state transition with a carefully scoped lock.

### 2. High: Calibration is not tied to frame size or orientation

**Files:** `backend/calibration/ground_plane.py:33-45`; `desktop/pages/calibration.py:80-96`; `backend/calibration/height.py:25-27, 112-116`

Calibration stores only a homography. It does not store the image dimensions or orientation used to derive it, and capture/calibration do not request a fixed resolution. Height estimation builds camera intrinsics from the current frame dimensions while reusing the saved homography.

**Trigger:** A camera supplies a different resolution during evaluation than during calibration, or the calibration image and live image have different rotation/mirroring. Floor coordinates can then be wrong, affecting cross-camera identity matching; height measurements can also be wrong.

**Confidence:** Source-inspection finding; camera-specific behavior and accuracy were not measured.

**Suggested fix:** Store and validate calibration dimensions and orientation. Normalize frames to the calibrated geometry or require recalibration when camera geometry changes. Make calibration from files apply the same orientation settings as live capture.

### 3. Medium: Camera read failures are silently retried

**File:** `backend/media/sources.py:107-129`

When a live capture read fails, the source sleeps briefly and retries. It does not mark the camera offline or report a failure to the worker/UI.

**Trigger:** A camera is unplugged or stops delivering frames during a live session. The UI does not explicitly identify the disconnected view. Old observations remain in the scoring window for up to six seconds, after which the result can become incomplete or unevaluable without explaining that the camera disconnected.

**Confidence:** Source-inspection finding; unplug behavior was not exercised on hardware.

**Suggested fix:** Track consecutive read failures, report camera health to the UI, and clearly identify which views have stopped contributing evidence.

### 4. Medium: Capture can be released while its read thread is still running

**File:** `backend/media/sources.py:137-140`

`close()` waits at most one second for the capture thread, then releases the capture even if that thread is still in `read()`.

**Trigger:** A camera backend blocks in `read()` longer than one second during stop or disconnect. The read thread may outlive the close call or race with release; reopening the device on restart may then fail depending on the backend.

**Confidence:** Lifecycle risk from source inspection; not reproduced with physical cameras.

**Suggested fix:** Use a capture backend with bounded read timeouts or ensure the capture is not released while another thread is using it. Surface a failure if the reader does not stop cleanly.

## Test run

Command requested: `backend\\venv\\Scripts\\python.exe -m pytest -q`

Result: **82 passed, 19 errors**. The errors occurred during pytest temporary-directory fixture setup because Windows denied access to `C:\\Users\\ADMIN\\AppData\\Local\\Temp\\pytest-of-ADMIN` (`PermissionError: [WinError 5]`). They are setup errors and do not establish application test failures. The expected clean run of 101 tests could not be confirmed. Pytest also warned that it could not create its cache under `.pytest_cache` due to access denial.

## Not verified

- Runtime behavior on the RTX 5070 or with the configured CUDA 12 / TensorRT stack.
- Real USB-camera capture, unplug/replug, blocked reads, or long-duration live operation.
- Height accuracy against measured people and a real calibrated camera setup.
- Whether the identity-lock race reproduces under real camera timing.
- Physical Qt shutdown behavior while camera or model threads are blocked.

Private `data/app` and `data/footage` contents were not inspected. No source code, tests, or configuration were changed as part of this review.
