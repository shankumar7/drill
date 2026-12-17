# Task: review, harden and improve the Drill Evaluation project, and build the training pipeline

You are working on **SDD-MDAS Military Drill Evaluation** (Simulation Development Division, MCEME), in
`C:\Users\ADMIN\Desktop\drill` (GitHub: `shankumar7/drill`). The app watches a cadet doing foot drill and scores
each position against the drill précis. Read `README.md`, `docs/RULES.md`, `docs/FOOTAGE_INVENTORY.md`, `docs/PHONE.md`
and `agent_handoff/` (earlier review and handoff) before changing anything.

## The system as it is

- **Windows only.** It runs on one Windows 11 PC with an NVIDIA RTX 5070 (12 GB), Python 3.12, and the venv at
  `backend\venv`. macOS and Linux are out of scope. Start it with `backend\venv\Scripts\pythonw.exe -m desktop`
  (the Desktop shortcut "Drill Evaluation"). Run the tests with `backend\venv\Scripts\python.exe -m pytest -q`.
- **Desktop app:** PySide6 (`desktop/`). It has a startup splash, then these pages:
  - Dashboard
  - Evaluate (live: front and side cameras)
  - Squad
  - Cadets (photo registration)
  - Calibration (floor homography)
  - Cameras
  - **Record footage** (must stay: it is how drill-master data is collected)
  - History
  - Settings
- **Phone app:** an Android phone app in `android/`, connected to the PC through `desktop/phone.py` over Tailscale.
- **Pose:** RTMPose BodyWithFeet (26 keypoints, heels and toes) via `rtmlib` on `onnxruntime-gpu` (CUDA 12 build,
  sharing PyTorch cu128 DLLs). YOLO pose is the fallback. The code is in `backend/pose/`, with a One-Euro smoother.
- **Scoring:** rule-based, from the précis.
  - `backend/drill/features.py` holds the geometric features, `rules.py` the target ranges and tolerances, and
    `evaluator.py` finds holds and scores them.
  - Verdicts: PASS, NEEDS WORK, WRONG POSITION, INCOMPLETE, NOT EVALUABLE.
  - Marching is in `march.py` and is experimental.
- **Positions scored:** Savdhan, Vishram, Aaram Se, Samne/Dayne/Bayne Salute, Tezz Chal and Dheere Chal (the last
  two experimental).
- **Footage with no scoring yet:** Dayne/Bayne/Piche Mudh, Tham, Samne Ek Kadam Chal, Khuli/Nikhat Line Chal,
  Chalte Chalte Dayne/Bayne Salute, Salute And Chal, Tezz Chal And Salute, and Visharjan. Today's footage is one
  instructor per drill, 30 takes in total.
- **Squad:** multi-camera floor tracker in `backend/tracking/multicam_tracker.py`, with Kalman filtering,
  squad-motion compensation and duplicate merging. It is benchmarked with `scripts/benchmark_tracking.py`.
- **Identity locking:** `backend/identity/`.
- **AI coach:** `backend/coach/`.
  - Drill cues are built from the précis in English, Hindi and Hinglish.
  - A local Ollama model (`qwen2.5:7b`, portable in `tools/ollama`, models in `data/ollama`) phrases the English
    coaching only.
  - Its answers are fact-checked: it cannot change scores, invent numbers or swap left and right.
- **Recording:** `backend/media/recorder.py` records up to 4 cameras at once. Takes are saved as
  `Dataset/<Drill>/take_N/{front,side,back,corner}.mp4`, with `take.json` metadata and per-frame timestamp CSVs,
  at a constant frame rate on a shared clock.
- **Data:** everything lives in `data/app` (SQLite DB, settings, cadet photos, logs). Footage is in
  `data/footage`. `data/` is never committed.

## Hard rules

1. **Commits:**
   - Commit and push straight to `main` as `git -c user.name=shankumar7 -c user.email=shankumarpitta714@gmail.com commit`.
   - **Do not add any Co-Authored-By or AI attribution line.**
   - Commit in small, focused commits with clear messages.
   - Check `git status` first: other agents may have uncommitted work. Do not overwrite or revert it.
2. **Ask before deleting any file.** Proceed without check-ins otherwise.
3. **Keep the SDD logo** (`desktop/assets/logo.png`) on the splash, sidebar and reports. It is mandatory.
4. **Never weaken scoring honesty.**
   - A check with no clear camera view stays NOT EVALUABLE. Never guess.
   - An ML model must never silently replace the précis rules (see below).
5. **Cadet photos, faces and footage are personal data.**
   - Never upload them, put them in git, or send them to any online service. Everything stays on this PC.
   - The AI coach and all models run locally.
6. **Qt threads:** never destroy a running QThread (Qt aborts with 0xc0000409). Use `retire()` and `wait_all()`
   from `desktop/threads.py`. Close cameras (DirectShow) in parallel and off the GUI thread.
7. **Tests:** every bug fix gets a regression test. The full test suite must pass before each push.
8. **Verify, don't assume.** Run the app and check pages by screenshot. Say plainly what was tested on real cameras
   and what was not.

## Part 1: find and fix bugs

1. Review the whole codebase, prioritising these areas:
   - live camera threads and shutdown (`desktop/workers.py`, `backend/media/`)
   - identity locking under concurrent camera threads
   - calibration geometry (size, rotation and mirror)
   - the evaluator's hold detection and edge cases (no person, two people, partial views, a cadet leaving the frame)
   - the recorder (disk full, camera unplugged mid-take, take folders never overwritten)
   - the phone connection (reconnects, wrong code, network drop)
   - DB migrations
   - Settings save/restore
   - PDF export
   - Hindi/English i18n coverage
2. Reproduce each bug before fixing it, with a failing test where possible.
3. Investigate the intermittent crash at the end of pytest runs (noted in earlier handoffs) and the app startup test
   that times out while the AI coach model loads.
4. Write `agent_handoff/bug_report.md` listing every finding with:
   - severity
   - file:line
   - trigger
   - the fix and its commit
   - whether it was verified on hardware

## Part 2: make it more user friendly

The users are drill instructors, not programmers. Aim for one obvious path through every task. Required:

- **Plain English (and Hindi) wording.** No jargon such as "homography", "keypoint" or "IDSW" in the UI.
- **Clear empty states** and errors that say what to do next, for example "Front camera not found: check the
  USB cable, then press Retry".
- **Big touch-friendly controls** for use on the parade ground, and keyboard shortcuts.
- A **first-run setup wizard**: cameras, then calibration, then a test evaluation.
- **Live feedback** on the Evaluate page that is readable from 3 m away.

Do not remove features the user asked for, such as Record footage, without asking.

## Part 3: better processing and better AI evaluation

- **Profile the live pipeline** end to end and report frames per second per camera, pose latency and GPU memory.
  Make it faster where measurable, for example:
  - batched pose inference across cameras
  - an ONNX Runtime CUDA/TensorRT execution provider with an engine cache
  - skipping duplicate frames
  - pinned buffers

  Keep the One-Euro smoothing for display, and keep raw observations for scoring.
- **Make evaluation more robust:**
  - per-keypoint confidence weighting
  - rejecting frames with occluded feet
  - aligning views on the shared clock
  - choosing the best view per check
  - reporting a confidence for every verdict
- **Validate the rules against labelled footage** (Part 4). Report each check's accuracy and tune tolerances only
  from that evidence. Document every change in `docs/RULES.md` with before/after numbers.

## Part 4: recording multi-drill footage, and training a model that predicts well

The user will record many drills with the **Record footage** page and wants that footage to train a model that
predicts well. Build this pipeline end to end.

### 4a. Recording protocol and labels

- In the Record page, add per-take labelling saved into `take.json`:
  - drill name (from the 20-drill list)
  - performer ID (anonymous code, not a name)
  - **overall label** (correct / incorrect)
  - **fault tags** (from the rule IDs in `backend/drill/rules.py`, for example `heels_together`,
    `left_knee_braced`), plus free notes
  - camera roles, lighting, and indoor or outdoor
- Write `docs/RECORDING_PROTOCOL.md` for instructors. It must cover:
  - **Variety:** many different performers, each drill done correctly *and* with each common fault done
    deliberately.
  - **Conditions:** different distances, lighting, uniforms and backgrounds, and several takes per performer.
  - **Targets:** a minimum count per drill (start at ≥ 30 correct and ≥ 30 faulty takes from ≥ 8 performers per
    drill).
  - **Camera placement:** front, side, back and corner.
- Add a **dataset dashboard**. It should show takes per drill and label, performers per drill, gaps, and
  unlabelled or broken takes. A script, `scripts/dataset_report.py`, prints the same.

### 4b. Training pipeline (local, on the RTX 5070)

- **Train on pose sequences, not raw pixels.** Extract RTMPose 26-keypoint sequences per view once and cache them
  (reuse `PoseCache`). Normalise them for body size, position and camera, and augment them: mirroring with
  left/right label swap, small rotations, time-warping and keypoint dropout.
- Build `backend/ml/` with three models:
  1. **Drill recognition:** which of the 20 drills is being performed, from a sequence.
  2. **Fault detection:** multi-label, one output per rule ID, for each held position or movement phase.
  3. **Movement scoring for marches and turns:** step timing, pace length and turn angle, where rules alone are
     weak.

  Start with a strong simple baseline (gradient boosting on the existing `features.py` features over time
  windows). Then add a small temporal model (1D-CNN/TCN or a light transformer over keypoints), trained in PyTorch
  on CUDA.
- **Honest evaluation:**
  - **Split by performer:** nobody in the test set appears in training. Hold out one fixed test set and never
    tune on it.
  - Report per-drill accuracy, per-fault precision/recall/F1 and a confusion matrix.
  - Report **calibration** (reliability and ECE) so confidence values mean something.
  - Always compare against the rule-based evaluator on the same takes.
- **Output:** `scripts/train.py` and `scripts/evaluate_models.py`, plus a versioned model registry in
  `data/models/`. Each model version records its metrics, dataset version (hash of take list and labels),
  training config and date, and `docs/MODEL_CARD.md` describes them.

### 4c. Using the model in the app, safely

- The rules stay the primary verdict. The model is added as:
  - an **automatic drill recogniser** (warn when the cadet does a different drill than commanded)
  - a **second opinion** on faults the rules may miss, with confidence shown
  - scoring for drills that have no rules yet, clearly marked "ML estimate, experimental"
- Every model-driven message cites the model version and its confidence. Below a confidence threshold, show
  nothing rather than a guess.
- **Promotion gate:** a new model version may replace the active one only if it beats the current version and the
  rule baseline on the held-out performer test set. Promotion is a deliberate step in Settings, never automatic.
- Add an **active-learning loop.** Flag takes where the rules and model disagree, or where the model is unsure, for
  an instructor to review and label. Their labels feed the next training run.

## Done when

- `agent_handoff/bug_report.md` exists and the fixes are pushed with tests.
- The UI improvements are in and checked by screenshot.
- The profiling report shows before/after numbers.
- Recording with labels works, `docs/RECORDING_PROTOCOL.md` exists, and the dataset report works.
- `backend/ml/` trains and evaluates on the existing 30 takes as a smoke test. It must say clearly that 30 takes
  are far too few for real accuracy. The full pipeline is ready to retrain when more footage is recorded.
- The model is integrated behind the promotion gate, and the full test suite passes.
- README is updated, and `agent_handoff/conversation.md` has a short handoff covering what was done, what was
  verified on real cameras, and what is left.
