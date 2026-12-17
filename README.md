# Military Drill Evaluation System

A desktop application that evaluates **foot drill** against the drill précis (*Drill Précis, Terminal Behaviour: NH Course*), for one cadet at a time. One computer with **two cameras (front and side)** follows the cadet, measures their posture in degrees and centimetres, and reports each check with the précis paragraph it comes from.

> **Status**
> - **Live evaluation on two cameras** (front and side), with cadet records, history and PDF reports. The scoring has been checked on the shared recorded footage; it has not yet been tried with real cameras on a parade ground.
> - **Switched off for now:** squad mode. The app is set up for one cadet and two cameras (front and side); the squad code and the squad sections below are kept for later.
> - **Experimental:** quick and slow march (pace rate). The algorithm works on synthetic marching; the shared clips are too short and hand-held to validate it.

---

## Architecture diagram

[![Architecture diagram for shankumar7/drill](https://gitdiagram.com/shankumar7/drill/diagram.png)](https://gitdiagram.com/shankumar7/drill)

## Contents

1. [Quick start](#quick-start-windows-evaluation-pc)
2. [Using the app](#using-the-app) · [Cameras and switching roles](#cameras-and-switching-roles) · [Keyboard shortcuts](#keyboard-shortcuts) · [Demo script](#presentation-demo-script)
3. [How it works: architecture](#how-it-works-architecture)
4. [Verdicts and how scoring works](#verdicts-and-how-scoring-works)
5. [Design decisions and why](#design-decisions-and-why)
6. [Can one PC evaluate a squad of 16?](#can-one-pc-evaluate-a-squad-of-16-with-four-cameras)
7. [Limitations](#limitations)
8. [Status and what is still needed](#status-and-what-is-still-needed)
9. [Development](#development)

---

## Quick start (Windows evaluation PC)

The software is built for and runs on the Windows evaluation PC with an NVIDIA GPU (developed on an RTX 5070). It is not supported on macOS or Linux.

1. Install **Python 3.11 or newer** from python.org (tick *Add to PATH*).
2. Right-click **`setup_windows.ps1`** → *Run with PowerShell*. It creates the environment, installs PyTorch with CUDA 12.8 when an NVIDIA GPU is present (required for RTX 50-series cards, which also need NVIDIA driver 570 or newer), installs everything else, and prints whether the GPU is in use.
3. Start the app with **`start_app.ps1`**, or run `backend\venv\Scripts\python -m desktop`.
4. Setup also puts a **Drill Evaluation** shortcut with the SDD logo on the Desktop and in the Start menu. Double-click it to start the app; no console window opens. To recreate it, run `powershell -ExecutionPolicy Bypass -File create_shortcut.ps1`.

The first evaluation downloads the pose model (internet needed once). App data (database, cadet photos, calibration, pose cache, settings) lives in the project's `data\app` folder, and new recordings go to `data\footage\Recordings`. Both are ignored by git, so cadet data never reaches GitHub. Back up the `data` folder to keep it. On first start, data from the old location `%APPDATA%\DrillEval` is copied over.

## Recording and local training

The setup guide opens Cameras, Calibration and a trial evaluation in sequence. Record footage remains on Ctrl+6. Use F9 to start or stop a take and Ctrl+D to inspect the selected recording folder, correct labels and review flagged takes. Front and side follow Cameras. Optional rear and corner devices are entered on Record footage. [Instructor recording protocol](docs/RECORDING_PROTOCOL.md) · [Model card](docs/MODEL_CARD.md) · [Review](agent_handoff/bug_report.md) · [Replay profile](agent_handoff/profiling.md).

From PowerShell at the repository root, using the Windows virtual environment:

```powershell
$python = "backend\venv\Scripts\python.exe"
& $python -m pip install scikit-learn
& $python scripts/dataset_report.py
& $python scripts/train.py --smoke
& $python scripts/evaluate_models.py
```

The smoke run uses the original 30 demonstrations. **These are far too few to establish accuracy.** No fault or movement ground truth is inferred. Smoke versions cannot be activated.

For labelled recordings use the following commands. The default folder is data/footage/Recordings. Pass the same --root path to train and evaluate for another recording location. The dashboard reads the selected recording folder. The report accepts a folder as a positional argument and otherwise scans all local footage.

```powershell
& $python scripts/train.py --epochs 30
& $python scripts/evaluate_models.py
```

The first real run freezes test performers. Inspect version metrics under data/models. Only Settings → Data & system → Choose trained model can activate an eligible model. After activation, run `scripts/evaluate_models.py --review` with the same interpreter for new recordings, then check flagged examples in Dataset. Retrain after instructor review. Rule scores remain authoritative. Never upload the data directory or locally generated reports.

## Using the app

The whole app works in **English, Hindi or Hinglish**. It asks for the language at every start; tick "Make this the default" to stop it asking, and change it later in Settings → General. Reports follow the language; saved data and CSV exports stay in English, and the labels drawn on the video stay in English letters.

The app opens on the **Dashboard**. The sidebar (with the SDD, MCEME logo and the project logo) switches between eight pages; the footer shows whether the GPU is in use.

| Page | What it does |
|---|---|
| **Dashboard** | Start page: cadets on the roster, evaluations saved, pass rate, evaluations this week, the latest results, and system status (GPU or CPU, which cameras are assigned and floor-calibrated). Quick buttons to *Evaluate a cadet*, *Set up cameras*. |
| **Evaluate** | One cadet, live, on the front and side cameras. Choose the **cadet**, choose the **drill**, press **Start live** (or **🔊 Call command**, which says the drill and then starts). You see both cameras with the skeleton drawn (body parts of failing checks in red/orange), the score and verdict, and every check with measured value, target, camera and précis paragraph. *Save to cadet record*, *Export PDF*. With *Lock by hand signal* on (the default), nobody is scored until the cadet raises one hand above the head, lowers it and raises the other; that person is then locked. *Re-lock cadet* asks for the signal again. |
| **Cadets** | Roster: name, number, unit, **height** (height sets the measurement scale for single-camera footage). **Register cadet** also takes **two photos: front (face) and side**, from any connected camera (or from a file). They are stored only on this PC in `data\app\cadets\<id>\front.jpg, side.jpg`, and deleting a cadet deletes the photos. Can import names and photos from the old app's `cadets.db` (PINs are not imported). |
| **History** | Saved results per cadet, every check of a selected result, a **score-over-time chart** (green = pass, red = not passed, dashed line = pass mark 80), and **Export CSV** with every check's result (opens in Excel). |
| **Cameras** | Which camera is front and which is side, with live previews. See below. |
| **Record footage** | Records **up to four cameras at once**, in sync, to build the drill dataset for training. Choose the drill, an anonymous code, labels, conditions, notes and the folder, then press *Connect cameras* and *Start recording*. Each take is saved as `Dataset\<Drill>\take_N\front.mp4, side.mp4`, the same layout as the shared footage, so `scripts\evaluate_take.py` and `scripts\inventory_footage.py` read it directly. It also writes `take.json` (drill, cadet, instructor, time, cameras, frame counts) and per-camera frame timestamps. A take is never overwritten, a file is only named `.mp4` once it is closed properly, and recording refuses to start with less than 2 GB free. |
| **Calibration** | (Where to put the cameras, with exact distances: [docs/camera_placement.svg](docs/camera_placement.svg).) Once after mounting the cameras: put four markers at the corners of a measured rectangle on the parade ground, then click them in each camera's image (front-right, front-left, rear-left, rear-right). |
| **Settings** | Five tabs. **General:** instructor and unit (printed on reports). **Evaluation:** pass mark (default 80), default cadet height, quick-march standard (unit 120, recruits 135, rifle units 140, NCC boys 116, NCC girls 110 paces/min). **Pose model:** model, RTMPose accuracy (balanced / most accurate / fastest), YOLO weights, GPU or CPU; a change reloads the model in the background. **Recording & photos:** recordings folder, resolution, frame rate, and whether both cadet photos are required. **Data & system:** open the data folder, back up data to a .zip, and GPU / CUDA / ONNX Runtime / disk information. Unsaved changes are marked, *Undo changes* and *Restore defaults* are available, Ctrl+S saves, and leaving the page with unsaved changes asks first. |

### Phone camera

An Android phone can be the one camera: see [docs/PHONE.md](docs/PHONE.md), which also lists what a single camera can and cannot judge.

### Cameras and switching roles

The **Cameras** page decides which physical camera plays which role.

- **Find cameras:** *Detect USB cameras* finds every connected USB camera and shows a live preview of each. Network cameras and phones are added by URL (`rtsp://…`, or an IP-webcam app's `http://phone-ip:8080/video`).
- **Assign or switch roles:** each camera card has a *Role* dropdown (Front / Side / Not used), and the role is written in large letters on its preview. **Giving a camera a role another camera already has swaps them**: set the side camera to *Front* and the old front camera becomes *Side* automatically. Press *Save camera roles*. A camera can never hold two roles.
- **Rotate / mirror:** for a camera mounted on its side, a phone filming in portrait, or a mirrored webcam. This applies everywhere: live evaluation, squad mode and calibration.
- **Demo camera:** a video file can be added as a camera. It plays at real speed in a loop, so live mode can be shown without any camera attached.

Roles are labels for people. The measurements never depend on them, because which way a cadet faces is read from the pose itself. Squad-mode calibration files are saved per role (`front.yaml`, …), so after physically moving a camera, recalibrate that role.

### AI coach: the path to a perfect position

Under the checks, the **Coach** panel lists the corrections that bring the cadet to a perfect position, most important first. Each correction is a word-of-command instruction with the measured and target values, for example "Bring the heels together until they touch. (measured 35 cm, target ≤ 18 cm)". The panel also shows what was already correct, what the instructor must check by eye, and what no camera saw. The coaching goes into the PDF report and is saved with the result.

- **Drill cues (always on, offline):** built from the précis wording for every check. No AI needed.
- **Local AI coach (optional):** a language model running on this PC's GPU through [Ollama](https://ollama.com) rewrites the corrections as a short instructor's briefing, in English, Hindi or Hinglish. Press **✨ Ask AI coach** when you want the briefing. Nothing leaves the PC.
- **Safe by design:**
  - The model gets only the measured facts and never sets a score or verdict.
  - It must answer in a fixed JSON format with one instruction per fault.
  - An answer that invents a number, or drops a correction, is rejected, and the drill cues are shown instead.
- **Set up once:** `powershell -ExecutionPolicy Bypass -File start_ai_coach.ps1` downloads the official portable Ollama into `tools\ollama` and `qwen2.5:7b` (4.7 GB; it fits next to the pose model in the RTX 5070's 12 GB) into `data\ollama`. Nothing is installed in Windows and nothing runs at login: the app starts Ollama in the background (no window) the first time the coach is needed. Then choose the model and language under **Settings → AI coach** and press **Test AI coach**.

### Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+1 … Ctrl+8 | Dashboard, Evaluate, Cadets, History, Cameras, Record footage, Calibration, Settings |
| Ctrl+E | Start / stop live (Evaluate) |
| Ctrl+S | Save the result to the cadet's record |
| Ctrl+P | Export the PDF report |

### Presentation demo script

About ten minutes. With no cameras attached, add `front.mp4` and `side.mp4` from a take in `data/footage` as *video cameras*.

1. **Dashboard:** the project at a glance, and whether the GPU is in use.
2. **Cadets:** add two or three cadets with their heights.
3. **Cameras:** set the front and side cameras and save. Swap them with one dropdown to show how roles work.
4. **Evaluate:** choose the cadet and *Vishram*, press **Start live**. Walk through the skeletons, the measured heel gap, the précis references and the verdict.
5. **Wrong position:** choose another drill while the cadet stands still: the verdict is **WRONG POSITION**. A cadet cannot pass by doing a different drill.
6. **Save and PDF:** save to the cadet's record (Ctrl+S), export the PDF (Ctrl+P).
7. **History:** the score chart and CSV export.

Recorded takes are not evaluated in the app. From the command line, `python scripts/evaluate_take.py <take folder>` scores one.

---

## How it works: architecture

### The pipeline

```mermaid
flowchart LR
    subgraph Input
      V[Recorded videos<br/>front / side / back] --> S[Audio alignment<br/>media/audio_sync]
      L[Live cameras<br/>USB / RTSP] --> T[Timestamped frames<br/>media/sources]
      S --> T
    end
    T --> P[Pose estimation<br/>pose/estimators<br/>YOLO11 or RTMPose+feet]
    P --> M1[Single cadet:<br/>follow the main subject<br/>drill/take]
    P --> M2[Squad:<br/>feet onto the floor,<br/>multi-camera tracker<br/>tracking/, squad/]
    M1 --> O[Per-cadet observations<br/>time, camera, pose]
    M2 --> O
    O --> H[Hold detection<br/>drill/evaluator]
    O --> MR[March rhythm<br/>drill/march]
    H --> F[Features in degrees and cm<br/>drill/features]
    F --> R[Recognise position,<br/>score précis rules<br/>drill/rules]
    MR --> R
    R --> VD[Verdict]
    VD --> UI[Desktop app<br/>desktop/]
    VD --> DB[(SQLite<br/>store/db)]
    UI --> PDF[PDF report]
```

1. **Frames with real timestamps** (`backend/media/sources.py`). A recorded frame's time is `frame / fps + offset`, so replaying a take always gives the same result. A live frame is stamped with the monotonic clock when captured; only the newest frame is kept, so a slow computer never builds up lag.
2. **Audio alignment** (`backend/media/audio_sync.py`). Phones started by hand begin at different moments, but they all hear the same stamps and words of command. The onset envelopes of their audio are cross-correlated to find each view's offset. A view whose sound is too unclear is reported as "not aligned" rather than silently assumed in sync.
3. **Pose estimation** (`backend/pose/`). One interface for two models: **RTMPose body-with-feet** (26 points including heels and toes, needed for the 30° foot angle and toe gap) when it can be downloaded, otherwise **YOLO11-pose** (17 points). Rules ask for joints by name, so they work with either. Results for recorded videos are cached on disk.
4. **Who is who.**
   - **Single cadet** (`backend/drill/take.py`): every person is tracked within each view, and the dominant one (in view longest, nearest) is the cadet. Bystanders appear *at the same time* as the cadet and are never merged; pieces of the cadet's track split by a moved hand-held camera are joined. Duplicate detections of one person (a box inside a better one *whose joints coincide with it*) are dropped; a cadet standing behind another has different joints and is kept. In live mode the same cadet is followed from frame to frame, so a passer-by is never swapped in.
   - **Squad** (`backend/tracking/`, `backend/squad/`): each camera is calibrated to the floor (a homography from pixels to centimetres). Each detected cadet's foot point is projected onto that shared floor, and all cameras vote for the same physical position. Identity lives on the floor, not in a camera: Kalman filters with optimal assignment keep **one ID per cadet**, a cadet hidden from every camera is re-acquired with the same ID, and while hidden their predicted position follows the rest of the squad. Roll call attaches names by formation slot.
5. **Hold detection** (`backend/drill/evaluator.py`). Positions are judged while *held*, not while moving into them. Movement is measured between poses 0.2 s apart, after averaging over five frames (model jitter is not movement), using the 85th percentile of joint movement (raising one arm into a salute moves only a few joints). The median over all cameras decides, so one shaky view cannot break a hold.
6. **Features** (`backend/drill/features.py`). For every pose: which way the cadet faces *this camera* (front, back or profile, read from the pose, not the camera label: a cadet who turns is still measured correctly), then angles (knees, elbows, upper arm, trunk lean, shoulder tilt) and distances in centimetres (heel gap, arm to trouser seam, hands behind the back). Pixels become centimetres through the cadet's height, or exactly through the floor calibration in squad mode.
7. **Rules** (`backend/drill/rules.py`, `backend/drill/march.py`). Each check is data: précis wording and paragraph, the feature it measures, the views that can judge it, a target range and a tolerance. For each check the best available camera's median over the hold is scored. The full list is in [docs/RULES.md](docs/RULES.md).
8. **Verdict** (next section), then **storage** (`backend/store/db.py`, SQLite: cadets, sessions, results with every check) and the **PDF report** (`desktop/report.py`, rendered by Qt with camera snapshots).

### Module map

| Path | Responsibility |
|---|---|
| `backend/media/sources.py` | `VideoFileSource` (session time → frame), `LiveCameraSource` (threaded capture, newest frame only, rotation/mirror, video files as looping demo cameras) |
| `backend/media/cameras.py` | Camera roles, USB detection, device parsing, rotation/mirroring, role validation |
| `backend/media/audio_sync.py` | Offsets between views from their audio; ffmpeg decoding (bundled via `imageio-ffmpeg` on Windows) |
| `backend/pose/skeleton.py` | COCO-17 / Halpe-26 schemas, `Pose` with named joints, foot point, pixel height |
| `backend/pose/estimators.py` | YOLO11 and RTMPose estimators, automatic fallback, on-disk `PoseCache` |
| `backend/drill/features.py` | Facing per camera; angles and centimetre distances |
| `backend/drill/rules.py` | Positions, checks with précis references, essential checks |
| `backend/drill/evaluator.py` | Holds, position recognition, scoring, coverage, verdicts |
| `backend/drill/march.py` | Quick/slow march: pace rate from ankle and arm rhythm, pace length, arm swing |
| `backend/drill/take.py` | Loading a recorded take: alignment, pose, main-subject tracking |
| `backend/calibration/` | Floor homography per camera; four-marker rectangle calibration |
| `backend/tracking/multicam_tracker.py` | Floor-plane multi-camera tracker with persistent IDs and roll call |
| `backend/coach/` | Coaching: précis-based drill cues, optional local AI coach (Ollama) with a fact check on its answers |
| `backend/squad/engine.py` | Squad pipeline: poses → tracker → per-cadet histories → evaluation |
| `backend/store/db.py` | SQLite storage, migration of older databases, import from the old app |
| `desktop/main_window.py` | Sidebar, navigation, shortcuts, GPU status |
| `desktop/pages/` | Dashboard, Evaluate, Squad, Cadets, History (chart, CSV), Cameras (roles, previews), Calibration, Settings |
| `desktop/workers.py`, `desktop/squad_worker.py` | Background threads: take evaluation, live single cadet, squad |
| `desktop/overlay.py`, `widgets.py`, `report.py`, `theme.py`, `settings.py` | Skeleton drawing, shared widgets, PDF, styling, settings |
| `scripts/` | `evaluate_take.py` (CLI report), `inventory_footage.py`, `compare_camera_layouts.py` |
| `tests/` | 46 tests, plus a drill-square simulator (`drill_sim.py`): four calibrated cameras, occlusion, detector noise, spectators |

### Threads in the app

Pose estimation and camera capture never run on the window's thread. `TakeWorker` evaluates a recorded take and reports progress. `LiveWorker` and `SquadWorker` read cameras, run pose, update the tracker and re-evaluate the last 6–8 seconds every half second, sending frames and results back through Qt signals. In live mode each camera runs on its own thread and never waits for the other, the person detector runs beside the pose network, the drill rules are scored in a separate process, and frames are dropped rather than queued when the window is busy. The pose model is loaded once and shared.

---

### Pose model choice and accuracy

Measured on the shared footage on the RTX 5070:

| Model (Settings → Pose model) | Speed | Result on the 11 evaluable takes |
|---|---|---|
| RTMPose-m, *Balanced* (default) | 31 ms per frame | 6 PASS; Savdhan 96, Vishram 92, Samne/Dayne Salute 95 |
| RTMPose-x, *Most accurate* | 52 ms per frame | 6 PASS; Vishram 95, but feet angles less stable and one march take not evaluable |

The larger model is not better overall on this footage, so Balanced stays the default. Live mode smooths the drawn skeleton with a One-Euro filter (steady when still, no lag when moving); measurements always use the unsmoothed poses, taken as medians over the hold.

## Verdicts and how scoring works

Each check is scored on a sliding scale: **100** at the ideal value (the middle of a two-sided target, or one tolerance inside a one-sided limit), falling smoothly to **85** at the edge of the target, then linearly to **0** one tolerance outside it. So two cadets who both pass a check still get different scores if one is closer to ideal. A check is PASS inside its target, CLOSE within half a tolerance outside it, and FAIL beyond that. A check no camera could see is **NO VIEW**, never a guess. Checks a camera cannot judge (fists closed, eyes front) are listed for the **instructor**.

| Verdict | When |
|---|---|
| **PASS** | Average ≥ 80, no FAIL, the commanded position was held, and enough was seen (below). |
| **NEEDS WORK** | Any check FAILs, or the average is below 80. |
| **WRONG POSITION** | The cadet held a different position from the one commanded (Aaram Se and Vishram look alike and are accepted for each other). |
| **INCOMPLETE** | Fewer than half of the camera-measurable checks were judged, or an **essential** check was seen by no camera (Savdhan: heels; Vishram/Aaram Se: heel gap and hands; Salute: hand and upper arm; marches: pace rate). This stops a cadet passing on the one or two checks a camera happened to see. |
| **NOT EVALUABLE** | Nothing could be judged. |

## Design decisions and why

| Decision | Why |
|---|---|
| **Identity on the floor, not per camera** | SORT, DeepSORT, ByteTrack and similar give each camera its own IDs and swap them when cadets pass behind each other. Appearance matching barely helps when everyone wears the same uniform. Every camera sees the same floor, so floor position is the reliable identity. |
| **Four corner cameras, not front/sides/back** | From the front the rear rank hides behind the front rank; from a flank each rank hides itself, so a side camera sees only the two end cadets. In simulation, corner cameras see every cadet at least twice, and identity switches dropped from dozens to none (`scripts/compare_camera_layouts.py`). |
| **Each measurement carries its error shape** | A camera measures left-right precisely but depth poorly, more so when far and low. Cameras at different angles then correct each other's weak direction. |
| **Facing read from the pose** | Camera labels cannot be trusted (in one take the "side" phone faced the instructor head-on), and cadets turn. |
| **Judge held positions** | The précis describes positions; the transition into them is not the position. |
| **NO VIEW instead of guessing** | The old code gave 100% for the foot angle when toe points were missing. A wrong confident number is worse than an honest gap. |
| **Units from the cadet's height** | Recorded single-camera footage has no floor calibration. The cadet's height gives about ±10% accuracy, enough to tell 12″ from 5″. Squad mode uses the floor calibration. |
| **Audio to align views** | Every phone hears the same stamps; this needs no clapperboard and no shared clock. |
| **Desktop app instead of a browser UI** | One Python program, no Node.js or web server, frames go straight from OpenCV to the screen, it works offline, and it is easy to install on one evaluation PC. |

## Can one PC evaluate a squad of 16 with four cameras?

**Yes, for the standing positions and marching, with an NVIDIA GPU and the four corner cameras.**

- **Compute.** Each time step needs one detector pass per camera and one pose estimate per visible cadet per camera (about 35–64). On an RTX 50-series GPU this is an estimated 10–15 evaluations per second across all four cameras. That's enough, because positions are judged over seconds and a quick-march pace takes 0.5 s. CPU only: about 1–3 per second, enough for standing positions. *These are estimates until benchmarked on the actual PC.*
- **Tracking.** `scripts/benchmark_tracking.py` simulates 40 parades. They cover 3 cameras (front/side/back) and 4 corner cameras, a 2×8 squad and a close 3×6 squad, five movements (static, quick march and halt, about turn, right turn and march, sway in place) and two detector qualities. Each is run 3 times. With a normal detector (6 px error, 8% missed, 1 spectator per camera), the four corners keep almost every identity through every movement. The 3-camera layout has 0–16 switches per scenario. The tracker:
  - follows the whole squad's movement, so step-off, halt and about turn don't lose anyone
  - matches confirmed cadets before new tracks
  - merges duplicate tracks of one cadet
  - learns how noisy the pose model really is on these cameras

  Together these cut identity switches by about half (11 432 → 5 884) and ghost tracks from 81 to 33. Most remaining switches happen with a very noisy detector (12 px, 20% missed, 3 spectators), where one far camera cannot place a cadet better than half the gap to their neighbour.
- **What cameras can and cannot judge.**
  - **Can:** arms, knees, posture, heel spacing, salute, turns and pace rate.
  - **Needs the heel/toe pose model:** foot angle and toe gap.
  - **Cannot:** eyes, fist and thumb position. They're too small at parade-ground distance.

## Limitations

- **Validated only on correct demonstrations.** All footage so far shows an instructor doing the drill correctly. Faults are caught in tests on synthetic poses, but not yet on real cadets making real mistakes.
- **Squad mode is tested in simulation only**, until a real squad is recorded with calibrated corner cameras.
- **Marching is experimental.** A pace rate is reported only when the rhythm is clearly periodic for at least 4 s; otherwise NOT EVALUABLE.
- **The salute's hand position is not in the précis we have.** Those checks use standard practice and are marked for instructor confirmation.
- **Vishram and Aaram Se look the same** to a camera (only the upper body relaxes), so one is accepted for the other.
- **Single-camera measurements depend on the cadet's height** being entered (default 172 cm): ±10%.
- **Turns** (dahine, bayen, pichhe murh) are not scored yet.

## Status and what is still needed

| Stage | Work | Status |
|---|---|---|
| 0 | Footage inventory; ground truth marked by an instructor | Footage received ([docs/FOOTAGE_INVENTORY.md](docs/FOOTAGE_INVENTORY.md)); instructor marks still needed |
| 1 | Foundation: tests, deterministic replay, audio alignment | **Done** |
| 2 | Pose layer: YOLO11 and RTMPose with heels/toes, GPU/CPU | **Done**; benchmark on the RTX 50-series PC pending |
| 3 | Floor calibration and multi-camera group tracking | **Done**, tested in simulation |
| 4 | Rules from the précis (Savdhan, Vishram, Aaram Se, Salute), verdicts | **Done**; all demonstrations pass |
| 5 | Movements | Quick/slow march experimental; turns planned |
| 6 | Desktop app | **Done** |
| 7 | Validation against instructor marks | Needs footage of cadets with known faults |

To finish, the project needs:

1. **A squad recording:** 6–16 cadets, four cameras at the corners (about 4.5 m high, landscape, 1080p), started together with one clap, each calibrated with four markers.
2. **Cadets making known mistakes**, marked by the instructor, to confirm faults are caught and to tune tolerances.
3. **At least 10 s of steady marching** from a fixed camera, to validate pace rate.
4. **Instructor confirmation** of the salute checks marked "standard practice".

---

## Changes in this version

- **Cameras page:** detect cameras, live previews, assign or **swap** front/side/back/corner roles, rotation and mirroring, video files as demo cameras.
- **Dashboard** start page with figures, recent results and system status; redesigned sidebar with the logo, page icons, shortcuts and GPU status.
- **History:** score-over-time chart and CSV export. **Evaluate:** recent takes, keyboard shortcuts.
- **Stricter verdicts:** WRONG POSITION when the cadet held a different position; INCOMPLETE when too little or an essential check was seen; a left-hand salute is caught.
- **Squad:** roll call asks who is on parade and refuses a mismatched count; dropped tracks leave the table and unseen cadets show as *out of view*; readable labels.
- **Fixes:** duplicate detections recognised by coinciding joints (keeps the cadet behind another); live mode follows one cadet; live PDF snapshots; replay stops when going live; cadet edits validated; unaligned views reported.
- **Repository:** legacy web UI, FastAPI server and unused modules removed.

## Development

Python 3.11+ (3.12 on the evaluation PC). Set up with `setup_windows.ps1`, then run the app, the tests, a command-line report, or the camera layout comparison:

```powershell
backend\venv\Scripts\python -m desktop
```

```powershell
backend\venv\Scripts\python -m pytest
```

```powershell
backend\venv\Scripts\python scripts\evaluate_take.py "data\footage\Drill Footages\Dataset" --all
```

```powershell
backend\venv\Scripts\python scripts\compare_camera_layouts.py
```

The GPU stack: PyTorch with CUDA 12.8 (for YOLO and the RTX 50-series), and `onnxruntime-gpu` 1.29 built for CUDA 12 (for RTMPose), which reuses PyTorch's CUDA and cuDNN libraries. Do not install the CUDA 13 build of onnxruntime-gpu: a second cuDNN in the same process crashes the app.

### Repository layout

```
desktop/        desktop app (PySide6): pages, background workers, overlay, PDF report, SDD and MDAS logos
backend/
  media/        timestamped video/camera sources, audio alignment
  pose/         pose models, named joints, cache
  drill/        features, précis rules, holds, verdicts, marching, take loading
  calibration/  floor homography per camera
  tracking/     multi-camera floor tracker
  squad/        squad engine
  store/        SQLite storage
tests/          pytest suite and drill-square simulator
scripts/        evaluate_take, inventory_footage, compare_camera_layouts
docs/           RULES.md (every check), FOOTAGE_INVENTORY.md
setup_windows.ps1, start_app.ps1, create_shortcut.ps1, start_ai_coach.ps1, requirements.txt
```

### Data policy

Footage, the cadet database, model weights and caches are never committed (`.gitignore`). Footage stays on the evaluation PC or a shared drive; `data/` is the local working folder for it.
