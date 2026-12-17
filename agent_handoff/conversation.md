# Agent Conversation and Handoff

## Report reviewed

The source review in `test_report.md` identified these areas:

1. `TargetLock` shared state could be accessed concurrently across live camera threads.
2. Floor calibration did not retain or validate capture dimensions and orientation.
3. Live camera read failures were silently retried and stale observations remained usable.
4. `LiveCameraSource.close()` could release a capture while its read thread was still running.

The report also recorded 82 passing tests and 19 pytest fixture setup errors caused by denied access to the Windows AppData temporary directory. It did not establish application test failures.

## Changes made

### Identity locking

- `TargetLock` now uses a reentrant lock.
- The complete `select()` state transition is serialized, preventing simultaneous camera threads from interleaving identity, enrollment, verification, gallery, and floor-state updates.

### Calibration geometry

- `GroundPlaneMapper` now stores frame width, frame height, rotation, and mirror metadata.
- Saved YAML calibration files carry this metadata and loading restores it.
- `matches_geometry()` rejects measurements when the current frame differs from the calibrated image geometry.
- `HeightEstimator` ignores a mapper whose frame geometry no longer matches.
- Calibration from live cameras and files is framed consistently by applying the configured role rotation/mirror before calibration.

### Camera health and shutdown

- `LiveCameraSource` now tracks consecutive read failures and exposes `health` plus `online`.
- Offline cameras are reported in the live status text.
- Their observations are removed immediately from the live scoring history.
- Camera close now joins the read thread for up to five seconds and does not release the capture if the thread is still alive.

### Test environment

- `pytest.ini` now uses a repository-local basetemp and disables pytest cache creation, avoiding the denied AppData temporary path and cache location from the report.
- Added a calibration metadata and geometry mismatch test.

## Files changed

- `backend/identity/lock.py`
- `backend/calibration/ground_plane.py`
- `backend/calibration/floor.py`
- `backend/calibration/height.py`
- `backend/media/sources.py`
- `desktop/pages/calibration.py`
- `desktop/workers.py`
- `pytest.ini`
- `tests/test_height.py`

## Verification status

Targeted tests:

- Identity, height, and camera tests: **18 passed**.

Full suite:

- The suite reported **102 passed**.
- The Python process then exited on Windows with status `-1073740791` (after test completion), so this is not yet a clean process-exit verification.
- The repository-local pytest temporary directory and disabled pytest cache prevent the original AppData and cache setup errors.

Run this repository test command:

```powershell
backend\venv\Scripts\python.exe -m pytest -q
```

Before treating the run as complete, verify:

- All tests pass, or any remaining failures are reproduced and recorded with the exact traceback.
- Live camera geometry tests cover resolution and orientation changes.
- Physical camera unplug/replug behavior is checked outside the pytest environment.
- PySide6 shutdown is checked with active live, pose, and judging workers.

## Remaining work for other agents

- Add a hardware test for a blocked `VideoCapture.read()`; OpenCV backends are outside guaranteed stop semantics.
- Improve geometry metadata for legacy calibration YAML files: legacy files lack dimensions and remain backward compatible by default.
- Exercise concurrent `TargetLock.select()` calls under a stress test and with the real face engine.
- Confirm that every live worker status/output path clearly exposes camera offline state.
- Validate height accuracy only against a real, measured calibration setup; source-inspection fixes do not prove physical accuracy.

## Additional findings from the current source review

These findings are against the current source tree. The earlier broad `select()` race and calibration dimension/orientation checks have since been added; they are not repeated below as current defects.

### 1. High risk: Live can be restarted before the old worker releases its cameras

**Files:** `desktop/pages/evaluate.py:490-499`; `desktop/workers.py:391-400`

On Stop, the page asks the worker to stop, waits only 2 seconds, retires it if still running, and immediately sets `self.live = None`, making Start available. The old worker releases cameras only in its `finally` block, after waiting for pose, detector, and scoring executors to shut down. If one of those tasks takes longer than 2 seconds, the old worker still owns the capture device when a new `LiveWorker` tries to open it. The failure path has the same window: `failed` is emitted before `finally` closes the sources, and the UI re-enables Start immediately.

**Trigger:** Stop and quickly restart while inference/scoring is in flight, or retry immediately after a live startup/runtime error. DirectShow may refuse the second open or the new session may attach inconsistently.

**Confidence:** The lifecycle ordering is confirmed by source. Whether a particular camera driver permits a second open is hardware-dependent; not tested on a physical camera.

**Suggested fix:** Keep Start disabled until the prior worker has actually finished releasing sources; emit a cleanup-complete signal after `finally` and transition the UI there. On failure, do the same before allowing restart.

### 2. Medium: Vishram can satisfy “both hands behind” with one wrist behind

**Files:** `backend/drill/features.py:149-154`; `backend/drill/rules.py:174-180, 186-189`

`wrists_behind_hip_cm` averages the behind-hip distance of the two wrists. The Vishram rule passes when that average is at least 7 cm, and this rule alone can satisfy the essential hands evidence group. It never requires each wrist to be behind the hip line.

**Trigger:** In a profile view, one wrist is about 14 cm behind the hip and the other is at the hip line. Their mean is 7 cm, so the “Both hands behind the back” check passes at its lower bound. The back-view clasp check is not available from the stated front + side camera layout, so it cannot catch this case there. Other measured checks can still be passing, allowing an overall PASS.

**Confidence:** The threshold and averaging behavior are confirmed by source; the stated values illustrate the triggering geometry, not a hardware test.

**Suggested fix:** Measure and score each wrist independently, require both to meet the behind-hip threshold, and show NO VIEW if either wrist cannot be assessed.

### 3. Medium: Vishram heel spacing is scored from ankle spacing

**Files:** `backend/drill/features.py:115-120`; `backend/drill/rules.py:125-128, 168-172`

The feature code computes both `ankle_gap_cm` and `heel_gap_cm`, but the Savdhan “Heels together” and Vishram “Heels 12 inches apart” rules use `ankle_gap_cm`. The measurement therefore does not correspond to the named drill criterion, even when heel keypoints are available.

**Trigger:** A cadet’s ankle centers and heel points have different lateral spacing, which can happen with foot turnout, shoe shape, or pose-estimator keypoint error. The app scores ankle separation against a heel-spacing target; near the thresholds this can turn a correct heel position into a failure or an incorrect one into a pass. Existing rule tests synthesize ankle spacing, so they do not validate this distinction against real feet.

**Confidence:** Feature/rule mismatch is confirmed by source. Its error magnitude and verdict impact need real-camera measurement.

**Suggested fix:** Use heel points for heel-spacing rules when confidently visible. If ankles are a fallback, identify that measurement and calibrate a separate target/tolerance rather than silently substituting it.

### 4. Medium: The back-view “hands clasped at small of back” feature ignores hand height

**Files:** `backend/drill/features.py:128-136`; `backend/drill/rules.py:178-180`

`hands_clasped_behind_cm` is the sum of wrist separation and horizontal displacement from the hip midpoint. It does not use wrist vertical position, despite the rule requiring the clasp at the small of the back.

**Trigger:** When a back-facing view is available, a cadet clasps wrists behind the body but substantially above or below belt height while keeping them close together and centered. The feature can still be within the rule’s `≤22 cm` limit. In the described front + right-side setup, this check is itself not observable because it only accepts `Facing.BACK`; the vertical-position defect applies if a back view is added or used for a take.

**Confidence:** Missing vertical component is confirmed by source; no physical demonstration was run.

**Suggested fix:** Include wrist height relative to the hip/belt line in the measurement and require both clasp proximity and acceptable vertical position.

### 5. Medium: Pose cache can reuse stale results or become permanently unreadable

**File:** `backend/pose/estimators.py:278-305`

The cache key hashes file size plus only the first 1 MiB, then uses that key as the complete video identity. A changed video with identical size and first MiB can reuse old poses. Cache writes also write JSON directly to the final path, while loads do not catch malformed JSON.

**Trigger:** A same-length video is changed after the first MiB without changing the prefix (for example, re-encoding or replacing later frames while preserving size), or the app/disk is interrupted during a cache write. The former can silently score stale poses; the latter causes `json.loads` to raise on the next evaluation instead of treating the cache as a miss and recomputing.

**Confidence:** Both failure paths follow directly from the cache key/read/write code; not reproduced with a generated video.

**Suggested fix:** Use a full content digest or a robust multi-region fingerprint with size/metadata validation. Write to a temporary file and atomically replace the cache; treat invalid cache JSON as a cache miss and recompute.

### 6. Low: Identity status reads are not protected by the identity mutex

**Files:** `backend/identity/lock.py:149-166`; `backend/identity/lock.py:228-233`

`select()` now holds the reentrant mutex for its full state transition, but `status()` iterates `self.views.values()` and `camera_mode()` reads `self.views` without that mutex. These are called while camera workers can still be adding/updating per-view state.

**Trigger:** At live startup, the status poll overlaps the first selection that inserts a view state. `list(self.views.values())` can race with that insertion; if iteration raises, the live worker’s outer error handler stops the session. `camera_mode()` can also display a transient value during state changes.

**Confidence:** Unsynchronized access is confirmed by source; the short startup race was not reproduced.

**Suggested fix:** Use the same mutex in `status()` and `camera_mode()` while copying the data they need.

### 7. Medium residual: A permanently blocked camera read leaves its daemon thread and capture open

**Files:** `backend/media/sources.py:111-140, 163-167`; `desktop/workers.py:391-400`

The current close path improves the earlier race by releasing the capture only after the reader exits. However, if `VideoCapture.read()` remains blocked beyond the 5-second join, `close()` returns without releasing it. The outer worker waits up to another 5 seconds for the closer and then can finish while the daemon capture thread is still alive.

**Trigger:** A driver/backend blocks indefinitely (or for longer than the combined timeout) during unplug or shutdown. The old thread can retain the device, preventing restart; repeated sessions can accumulate stuck daemon threads and native camera resources.

**Confidence:** Timeout and conditional release are confirmed by source. Actual blocking behavior depends on the camera backend and was not tested on hardware.

**Suggested fix:** Use a backend with bounded reads or an explicit cancellation mechanism. If the read cannot be stopped, keep the UI from restarting that device and report that cleanup did not finish.

## Review limits

No source code was changed during this additional review. I did not run more tests, inspect `data/app` or `data/footage`, or test physical cameras/GPU behavior. The pytest result remains the earlier 82 passed / 19 temporary-directory setup errors; later handoff notes indicate another run reached 102 tests but exited abnormally on Windows, which I did not independently reproduce.

## In-depth review: coach and height calibration (2026-12-16)

This is a static follow-up to the current `coach.py` and height-calibration code. It adds exact trigger chains and distinguishes code-confirmed behavior from hardware-dependent impact. No application files were changed, no tests were run in this pass, and private `data/app` / `data/footage` contents were not inspected.

### A. AI coach output checks do not establish that advice matches the fault

**Files:** `backend/coach/coach.py:298-334, 337-373`; `tests/test_coach.py`

The model returns one summary and one string per measured correction. `check_answer()` verifies the shape, number of strings, duplicate strings, minimum word count, numeric tokens, and some left/right preservation. It does not verify that a correction addresses its assigned `check`, or that the summary agrees with the verdict. `ai_coaching()` then zips accepted strings to the app's correction objects and appends each object's measured/target detail to that string.

**Concrete triggers and effects:**

- If two different faults are returned in reverse order and their cues do not contain a uniquely checked side, the validator accepts them; the app then attaches fault A's measurement/target to fault B's sentence (or vice versa).
- A generic instruction such as “Keep your posture steady and prepare for the next command” can pass the four-word check even when the corresponding fault is “feet 30 degrees” or “hand at eyebrow.” The app presents it as a specific correction and appends that fault's numeric detail, giving the impression the generic instruction addresses that measurement.
- A summary such as “The cadet passed” is not checked against `fact_sheet["verdict"]`; it can be shown for a NEEDS WORK result. Only WRONG POSITION gets a fixed app-authored sentence prepended.

The prompt asks the model not to drop faults or judge the verdict, but those are instructions, not enforced checks. Existing tests reject an empty correction list, a clearly invented score of 97, duplicates, and one wrong-side case. They do not cover reordering, generic advice, or a false verdict summary.

**Confidence:** Confirmed by validator and caller logic. No model output was run in this pass.

**Suggested fix:** Keep check identity alongside each response and validate meaning/order, or avoid asking the model to produce the corrective action. A safer pattern is to use the fixed cue for the actual correction and let the model rewrite only a non-authoritative transition/summary that is checked against the verdict. At minimum, never attach a correction's measurement to unverified free text.

### B. Invented small numbers pass the “no invented numbers” guard

**Files:** `backend/coach/coach.py:295-302, 321-325`

`_allowed_numbers()` adds every integer from 0 through 10 to the allowed set to permit instruction numbering. Consequently any output number in that interval passes even when it is not in the facts. The `0.6` tolerance widens this further: for example, 5.5 is accepted because it is within 0.6 of allowed 5 or 6.

**Trigger:** The model says “raise the elbow by 5 cm,” “hold for 3 seconds,” or uses another unmeasured value between 0 and 10. `check_answer()` accepts the number. The system prompt says to write no numbers, but the guard is explicitly supposed to catch those the prompt fails to prevent.

**Confidence:** Confirmed by the allowed-number calculation; not executed as a test.

**Suggested fix:** Do not whitelist a global numeric range. If step numbering is needed, accept only a numeric prefix in a designated position and validate all other number tokens exactly against source facts; given the current UI adds details after generation, simplest is to reject all numeric tokens in model text.

### C. The address field allows evaluation facts to leave the PC

**Files:** `desktop/pages/settings_page.py:249-250, 263-289`; `desktop/settings.py:63`; `backend/coach/local_model.py:52-64, 80-103, 124-137`; `desktop/workers.py:37-46`

The Settings page accepts an arbitrary Ollama URL. `LocalModel._request()` sends HTTP requests to that URL without enforcing loopback. `ensure_running()` only uses a localhost prefix check when deciding whether it may start a local server; it does not restrict requests. `CoachWorker.run()` ignores the boolean returned by `ensure_running()` and calls `ai_coaching()` anyway when the request is not quiet.

**Trigger:** The operator sets an address such as a reachable LAN server or hosted Ollama endpoint. The coach posts its system prompt and facts to `/api/chat`. Those facts include drill position, verdict, correction names/status/direction, cues, and précis text; generic march cues can embed measured/target values. The payload does not include cadet photos/video or the cadet's name/ID in this code path, but drill performance facts still leave the PC. A user can also test a remote URL because the Settings probe asks the configured endpoint for its model list.

**Confidence:** Confirmed by request construction and call flow; no remote service was contacted.

**Suggested fix:** If the product promise is “nothing leaves this PC,” reject non-loopback hosts at save and request time (validate parsed hostnames/IPs rather than using `startswith`). Otherwise label remote endpoints clearly and state what evaluation data is sent before enabling them.

### D. A quarter-turn camera uses an incorrect intrinsic matrix for height

**Files:** `backend/calibration/height.py:25-27, 33-45, 112-118`; `backend/media/cameras.py:35-45`; `desktop/settings.py:45-47, 69-70`

`LiveCameraSource` and calibration apply 90°/270° orientation to the image. Height intrinsics are then built from the *oriented* width and the configured physical horizontal FOV, with the same focal length on x and y. After a quarter-turn, the image horizontal axis corresponds to the camera's original vertical sensor axis. Its FOV is the original vertical FOV, not the original horizontal FOV. Rotating the image also swaps the axes of the pixel-coordinate intrinsic matrix.

**Trigger:** A camera is configured with rotation 90 or 270 and its calibrated view is used for height estimation. `solvePnP()` receives points from the homography and this incorrect `K`; the resulting camera pose/elevation can be biased, and the subsequent ray-height calculation uses that pose. This can yield a plausible but wrong height, especially since the code only accepts estimates in the broad 120–220 cm range.

**Confidence:** The coordinate/FOV mismatch is confirmed from the matrix construction and image orientation. The numerical height error depends on camera sensor aspect/FOV and was not measured.

**Suggested fix:** Store calibrated camera intrinsics (including distortion) in the calibration, then rotate/transform the matrix consistently with the frame. If only HFOV is supported, derive the vertical FOV and axis mapping for each orientation; do not recompute focal length from the rotated width as though that width still represented physical horizontal FOV. The assumed 70° lens also needs a per-camera value or calibration because even unrotated estimates depend on it.

### E. INCOMPLETE can be described as Perfect

**File:** `backend/coach/coach.py:228-250`

When the verdict is INCOMPLETE but there are no failed or marginal measured checks, `fixes` is empty and the generic no-fixes branch selects the “Perfect on every check the cameras could see” summary. `not_seen` may list required checks immediately afterwards, so the card/report can say Perfect and then say no camera saw essential evidence.

**Trigger:** All judged checks pass, but coverage is low or an essential check is not evaluable. `PositionResult.verdict` returns INCOMPLETE; `rule_coaching()` has no correction to list and takes the Perfect branch.

**Confidence:** Confirmed by the verdict/summary branch ordering; not run against a constructed result in this pass.

**Suggested fix:** Give INCOMPLETE an explicit summary (“Visible checks passed; required checks still need a clear camera view”) and reserve Perfect for PASS.

### F. March coaching falls back to English when Hindi/Hinglish is selected

**Files:** `backend/coach/coach.py:27-63, 70-114, 217-220`; `backend/drill/march.py:34-53`

The hand-authored language tables cover IDs in `CUES`, but marching rules use IDs such as `cadence`, `pace_length`, and `arm_swing_forward` that are not in those tables. For these faults `corrections()` builds an English generic cue; `_cue()` finds no Hindi/Hinglish entry and returns that English cue. Only the measured/target detail is localized.

**Trigger:** A Tej Chaal or Dhire Chaal result has a marginal/failing marching rule and the selected coach language is Hindi or Hinglish. The instruction appears in English with a Hindi/Hinglish detail, despite the selected language.

**Confidence:** Confirmed by the IDs and table fallback; no UI test was run.

**Suggested fix:** Add translated cues for march rule IDs, or explicitly say those checks only have English coaching until translations exist.

### G. “Small of back” coaching confirmation is not surfaced in the coach's instructor-check list

**Files:** `backend/coach/coach.py:228-250`; `backend/drill/rules.py:209-223`; `README.md:235`; `docs/RULES.md:72-75`

Salute rules have measurable features and references marked `standard practice (confirm with instructor)`. `rule_coaching()` builds `instructor_checks` only from rules whose status is `not_measurable`, so camera-measured standard-practice salute checks are omitted from that explicit instructor-check list. The rule table/report still exposes the reference, so this is a missing coaching reminder rather than hidden scoring logic.

**Trigger:** A salute is scored and the coach panel/report is read without examining the rule reference. The instructor gets a machine verdict/correction for checks that project documentation says need instructor confirmation, but the coach does not repeat that caveat.

**Confidence:** Confirmed by how `instructor_checks` is built and by the rule refs. The UI's exact visibility of refs varies by view/report.

**Suggested fix:** Add a separate “confirm with instructor” property/category for standard-practice rules and carry it into the coach summary/report, distinct from checks that cannot be measured at all.

### H. Height sampling does not reject a horizontally cropped foot point

**Files:** `backend/calibration/height.py:75-92, 105-122`

`head_and_feet()` rejects a head near/above the top edge, a foot near/below the bottom edge, and a head outside the horizontal image bounds. It does not check whether either heel/ankle used to form `foot` is outside the left/right image bounds. Since pose coordinates are not clamped in `RtmPoseEstimator._poses()`, a confident predicted foot point can be out of frame and still be projected through the ground homography.

**Trigger:** The cadet is partly clipped at the left or right edge while the head and knees remain visible; the model returns confident heel/ankle coordinates outside the frame. HeightEstimator can accept the resulting value if it happens to fall in 120–220 cm, and after 15 samples it can feed that height into live scoring when no roster height is selected.

**Confidence:** Missing bound check and use of coordinates are confirmed by source. Whether RTMPose emits such coordinates with sufficient confidence and a plausible height on this setup needs runtime validation.

**Suggested fix:** Check all keypoints used for head and floor contact against image bounds before estimating height; reject edge-truncated feet rather than letting the homography extrapolate.

## Verification boundary

This analysis is based on source paths and current call sites. I did not rerun the test suite, call Ollama, validate an AI response against the guard, or use a physical camera. The conclusions above about acceptance paths and data routing are code-confirmed; user-visible frequency and physical measurement error remain unverified.

## Additional review: voice commands and recording pipeline (2026-12-16)

This section records further source findings from the voice and camera-recording paths. It is a static review; no audio devices, microphones, cameras, or encoder failures were exercised.

### 1. High: Recording shutdown can block forever after the encoder thread exits

**Files:** `backend/media/encoder.py:75-90, 97-109`; `backend/media/recorder.py:129-148, 254-284`

`VideoEncoder.write()` adds frames to a bounded queue and drops new frames when it is full. If ffmpeg exits and `_pump()` gets `BrokenPipeError`/`OSError`, `_pump()` catches it and exits, leaving the queue with no consumer. Later `release()` performs a blocking `queue.put(None)` with no timeout before joining the pump thread.

**Trigger:** ffmpeg fails during recording, and the camera thread has filled the 90-frame queue before the operator presses Stop. `release()` blocks forever waiting for queue space that can never appear. `MultiCamRecorder.stop()` calls each camera's `end()` synchronously, so the Record page's Stop action and shutdown path can hang.

**Confidence:** Deadlock path confirmed from queue producer/consumer code; encoder failure and a full queue were not induced.

**Suggested fix:** Make release failure-safe: use a nonblocking/sentinel-with-timeout strategy, detect a dead pump/process, and ensure stop can terminate the child and unblock the queue. Report failed output instead of waiting indefinitely.

### 2. Medium: Dropped encoder frames are counted as written and shorten the video timeline

**Files:** `backend/media/encoder.py:75-80`; `backend/media/recorder.py:169-177, 129-148, 286-308`

When the encoder queue is full, `VideoEncoder.write()` drops a frame and increments `writer.dropped`. The camera thread nevertheless increments `stats.written` for every call. It therefore believes the output has all frames needed to represent elapsed time and does not repeat/pad the dropped slot. In the final metadata, `frames_written` uses this attempted-write count and omits `stats.dropped`.

**Trigger:** Encoding falls behind for one camera (high resolution/FPS, slow disk, or encoder pressure). That camera's output has fewer actual frames at the fixed FPS, so its playback clock runs shorter than elapsed capture time. If cameras drop different counts, the views drift relative to each other. The CSV records capture times, but the take loader scores the MP4s and does not use that CSV to repair the lost-frame timeline; the MP4 encoder also writes video only, so audio alignment cannot correct it.

**Confidence:** Counting/drop flow is confirmed from source. Actual frequency depends on hardware load and was not measured.

**Suggested fix:** Preserve timeline slots when an encoded frame is dropped (repeat the previous frame or write a timestamped/VFR stream), track accepted/encoded frames separately from attempted frames, and include the real dropped count in `take.json` and the UI.

### 3. Medium: Voice commands can still execute after the operator turns voice off

**Files:** `desktop/voice.py:43-48, 66-97, 168-181`

`RecognitionWorker.stop()` appends a `None` sentinel to the job queue. It does not clear queued utterances or set a cancellation flag. The worker processes every item before the sentinel and can emit `command` signals after `VoiceListener.stop()` has turned off the microphone and returned.

**Trigger:** Whisper/speaker verification is behind the microphone queue when the operator turns voice off. Up to three queued utterances (and the active transcription) can still be recognized and routed through `MainWindow._voice_command()` after the UI says Voice off. This can change the commanded drill or stop live evaluation unexpectedly. If voice is turned back on immediately, the old worker can also overlap the new worker and temporarily retain a second speech model on the GPU.

**Confidence:** Queue order and signal path are confirmed; the exact delay depends on Whisper/model load.

**Suggested fix:** Invalidate a voice-session generation on stop, clear pending utterances, and ignore results from a stopped generation. Wait for or safely cancel the old worker before starting another recognition model.

### 4. Medium: Phrase matching fires on command words inside ordinary or negated speech

**File:** `backend/voice/commands.py:40-68`

The matcher scores every word window and accepts any alias with score at least 0.75. It does not check whether the command is the user's intent, whether it is negated, or whether surrounding words change the meaning. Short aliases such as `stop`, `salute`, and `attention` match exactly inside otherwise ordinary speech.

**Trigger:** The recognizer returns text such as “do not stop yet” or “we will do the salute next.” Normalization leaves the alias as a one-word window; `_best_window()` gives it an exact match and `match_command()` emits halt/salute. `MainWindow._voice_command()` immediately routes it to evaluation.

**Confidence:** The matching path is directly confirmed; speech recognition transcription and real false-activation rate were not tested.

**Suggested fix:** Require a standalone command form or wake phrase, reject negated/quoted contexts, and avoid generic aliases such as `stop` unless the operator intentionally uses them as commands. Show the recognized phrase and require confirmation for commands that stop/change a live evaluation if false activation is unacceptable.

### 5. Medium: Voice enrollment can use speech captured before enrollment was requested

**Files:** `desktop/voice.py:41-45, 50-64, 75-88, 150-154`

The audio queue stores utterance arrays without capture timestamps/session tags. `start_enrollment()` flips `self.enrolling`; the recognition thread checks that flag only when it later dequeues each utterance. It does not discard jobs already queued before the enrollment button was pressed.

**Trigger:** Recognition is busy and the queue contains utterances captured before the instructor starts enrollment. Those older clips are embedded as enrollment samples, potentially mixed with the intended five commands. While enrollment is active, ASR is skipped, so the UI does not show what phrases were used as samples.

**Confidence:** Queue/flag ordering is confirmed by source; occurrence requires backlog and was not run.

**Suggested fix:** Tag submitted audio with a monotonic capture time or session ID and accept only clips captured after enrollment starts. Flush the queue and any in-flight result when enrollment begins; consider requiring a user-visible five-clip capture sequence with per-clip confirmation.

### 6. Low/Medium: “Obey only enrolled voice” accepts any speaker until enrollment exists

**Files:** `desktop/voice.py:83-88`; `desktop/settings.py:66`; `desktop/main_window.py:131-138, 194-207`

Speaker verification runs only when both `voice_lock` is enabled and a profile is already enrolled. With the default lock checkbox enabled but no profile file, the worker skips speaker verification and accepts any speaker's matching phrase. The UI offers an enrollment button but the lock checkbox does not itself refuse commands or clearly change state when there is no profile.

**Trigger:** Voice commands are enabled on a fresh install or after clearing the voice profile, and someone other than the instructor speaks an alias. The checked “Obey only enrolled voice” control does not authenticate that speaker until enrollment completes.

**Confidence:** Confirmed by the condition. The setting comment says “once one is enrolled,” so this may be intended fallback behavior; the gap is that the UI label can imply enforcement before enrollment.

**Suggested fix:** Either block commands while lock is enabled and no profile exists, or make the UI state explicit (“voice lock unavailable—enroll instructor”) and require an intentional unverified mode.

## Scope and confidence

These are code-path findings, not measured field rates. I did not run tests, start voice recognition, call Whisper/ECAPA, or use an encoder/camera. The encoder deadlock requires ffmpeg failure plus a full queue; the voice false-activation and stale-enrollment cases depend on real timing/transcription, while the queue and matching logic that enables them is confirmed.

## Additional review: live window ordering and identity verification (2026-12-16)

This section adds findings from the independent camera completion and identity-verification paths. Source review only; no camera crossing test or live timing test was run.

### 1. Medium: Live scoring can retain out-of-window observations when camera results complete out of timestamp order

**File:** `desktop/workers.py:329, 363`

The worker appends each observation when that camera's inference future completes, then evicts old observations only from the left of the deque. Cameras run independently and can finish out of timestamp order. A delayed result from one camera can therefore be appended after newer observations from the other camera, behind the deque's left edge. The pruning loop stops once the leftmost timestamp is recent enough; an older item farther inside the deque survives and can be scored along with the current six-second window.

**Trigger:** One camera's inference takes longer than the other camera's, for example because its frame needs person detection or GPU execution is delayed. A camera frame captured before the window cutoff then completes after newer frames have already been appended.

**Effect:** The evaluator can combine stale pose evidence with current evidence. This is especially relevant for held-position scoring, where stale evidence can change medians or the detected position. The behavior is not guaranteed to be large, but the deque's timestamp-order assumption is not enforced.

**Confidence:** Append-on-completion and left-only pruning are confirmed from source. I did not force asynchronous completion inversions in a running session.

**Suggested fix:** Prune all observations against the cutoff rather than only popping the left edge, or insert observations in timestamp order. Keep per-view queues if that makes the ordering and bounded-window invariant easier to maintain.

### 2. Medium: A weak face match can keep following the wrong cadet after a crossing

**File:** `backend/identity/lock.py:28-31, 303-316`

The code documents measured different-person face similarity as reaching 0.49 at the 99th percentile, while `FACE_KEEP` is 0.30. During ongoing tracking, `_verify()` returns `True` for every visible face with similarity at least 0.30; it rejects only scores below 0.30. Scores from 0.30 through 0.49 therefore keep the candidate as the target even though they fall in the recorded impostor range. `FACE_ACCEPT` is 0.50, but `_verify()` does not require that stronger threshold to preserve the current tracking candidate.

**Trigger:** Two cadets cross or occlude one another and the pose tracker transfers the bounding box to the other cadet. The replacement face is detected and its embedding scores between 0.30 and 0.49 against the locked gallery.

**Effect:** The identity lock can continue returning the other cadet as the selected subject, so subsequent live scores and any measured height samples can belong to the wrong person. The relatively loose keep threshold may reduce lock dropouts, but it also overlaps the stated different-person score distribution.

**Confidence:** Threshold comparison and the keep behavior are confirmed in source. The actual chance of this crossing scenario on the installed camera/model combination requires field validation.

**Suggested fix:** Treat scores below a threshold validated for low false acceptance as unverified; suppress scoring or require another independent cue (for example body/floor-position agreement) instead of keeping the candidate solely on a weak face match. Measure the false-accept rate on representative cadets before selecting the keep threshold.

### 3. Low: Requested capture resolution is skipped on the camera-backend fallback

**File:** `backend/media/cameras.py:32-45`

For integer USB devices, `open_capture()` requests MJPG and 1280x720 only when the DirectShow capture opens successfully. If DirectShow fails to open, the fallback `cv2.VideoCapture(device)` returns without calling `request_capture_size()`. The fallback may therefore select the backend's default resolution, contrary to the module comment that every camera open requests the same size.

**Trigger:** A USB camera cannot be opened with `CAP_DSHOW` but is available through OpenCV's default backend (for example MSMF), and its default mode is not 1280x720.

**Effect:** Live, calibration, and camera-probe sessions may use a different frame size or pixel format than intended. Calibration records the actual image geometry, but a backend/device mode change between calibration and use can invalidate it; resolution-dependent pose quality and throughput also differ from the documented setup.

**Confidence:** Fallback path is confirmed by source. I did not exercise DirectShow failure or backend negotiation on the target Windows machine.

**Suggested fix:** Apply the same capture-size request to a successfully opened fallback capture and record/check the actual negotiated mode; surface a clear warning when the camera cannot provide the calibrated mode.

## Verification boundary

No files under `data/app` or `data/footage` were accessed. I did not rerun tests, exercise physical cameras, induce inference delays, or measure identity false accepts. These findings are source-confirmed paths with runtime frequency left unverified.


## Windows review and local training · 17 December 2026

See [findings and commits](bug_report.md), [profiling](profiling.md), [recording protocol](../docs/RECORDING_PROTOCOL.md) and [model card](../docs/MODEL_CARD.md). The current checkout already supported 12 rule positions including turns and halt. Squad remains switched off as found. Record footage supports labelled training takes, two optional extra cameras and dataset review. The coach loads on demand. No score threshold changed.

Verified on the Windows PC with the project venv. **175 tests passed, exit 0 in 57.48 seconds.** Offscreen English and Hindi screenshots checked for eight pages with synthetic poses and no personal records. A hidden pythonw launch using the desktop entry point and an isolated database reported RTMPose ready and exited 0. Two-view LiveWorker replay exercised the RTX 5070. Local smoke version 20261217T055608083258Z used all 30 takes for training and replay, 61 cached views. Re-evaluation succeeded. No fault or movement target was supported, no independent accuracy was measured and nothing was promoted.

No physical cameras or handset tested. Next verify USB loss, disk exhaustion, crossing cadets, calibration changes, phone reconnect and instructor readability in the field. The earlier native teardown crash is not conclusively diagnosed. Collect verified positive and negative takes, independent performers and timed movement labels before drawing accuracy conclusions. Keep the frozen holdout separate. Settings promotion requires a strict improvement on matched overall correctness. Test directories under data/pytest are retained locally.
