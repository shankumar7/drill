# Military Drill Evaluation System

Automatic evaluation of foot drill for a **squad of cadets**. One computer with four cameras tracks every cadet with a persistent identity and scores each cadet's drill against the drill précis (*Drill Précis, Terminal Behaviour: NH Course*).

> **Status:** the desktop app works end to end on recorded footage: single-cadet evaluation of Savdhan, Vishram, Aaram Se and Salute, with history and PDF reports. Squad mode (floor calibration, persistent identities, per-cadet scores) is built and tested in simulation, and needs a recording of a real squad with the four corner cameras. Marching (pace rate) is experimental. The older code (`backend/api.py`, `web-ui/`, `main_gui.py`) is legacy and will be removed.

## Quick start (Windows, the evaluation PC)

1. Install Python 3.11 or newer from python.org (tick "Add to PATH").
2. Right-click `setup_windows.ps1` → *Run with PowerShell*. It installs everything, including PyTorch with CUDA for the RTX 50-series GPU, and reports whether the GPU is in use.
3. Start the app with `start_app.ps1`, or run `backend\venv\Scripts\python -m desktop`.

The first evaluation downloads the pose model (internet needed once).

## Using the app

| Page | What it does |
|---|---|
| **Evaluate** | One cadet: open a recorded take (a folder with `front.mp4`, `side.mp4`, `back.mp4`, any subset) or use live cameras, choose the commanded position and the cadet, press *Evaluate*. You see the aligned camera views with the skeleton (failing body parts in red), the score, and every check with measured value, target, camera and précis paragraph. It warns when the cadet held a different position than commanded. *Save to cadet record* and *Export PDF*. |
| **Squad** | All cadets at once with the calibrated cameras (live, or a recorded folder with one video per camera). Fall the squad in, press *Roll call*: cadets are named in roster order, front rank first from the right marker. The table shows every cadet's position, score and what needs work. |
| **Cadets** | Roster: name, number, unit, height (height sets the measurement scale). Imports names and photos from the old app's `cadets.db` (not the PINs). |
| **History** | Saved results per cadet, with every check. |
| **Calibration** | Once after mounting the cameras: put four markers at the corners of a measured rectangle, then click them in each camera's image. |
| **Settings** | Instructor, unit, quick-march standard (120 / 135 / 140 / 116 / 110), pose model, GPU/CPU, and camera devices (USB index or `rtsp://` URL). |

Data (database, calibration, pose cache, settings) lives in `%APPDATA%\DrillEval` on Windows, never in the repository.

What each check measures and where its target comes from: [docs/RULES.md](docs/RULES.md). The footage received so far: [docs/FOOTAGE_INVENTORY.md](docs/FOOTAGE_INVENTORY.md).

---

## Can one computer evaluate a squad of 16 with four cameras?

**Yes, for the standing drills and quick/slow march, if the cameras are placed right and a GPU is used.** Some details in the précis cannot be measured from cameras at parade-ground distance. The sections below give the numbers.

### 1. Compute

Each synchronized time step needs one person detector pass per camera (4 images) and one pose estimate per visible cadet per camera (about 16 × 2.2 ≈ 35–64 crops).

| Hardware | Expected rate (all 4 cameras) | Good enough for |
|---|---|---|
| NVIDIA RTX 50-series GPU (target machine; e.g. RTX 5050/5060, 8 GB), TensorRT FP16 | ~10–15 evaluations/s *(estimate)* | Standing positions, turns, salutes, quick/slow march (cadence and step length need ≥ 10/s) |
| CPU only (modern 8-core), OpenVINO/ONNX | ~1–3 evaluations/s *(estimate)* | Standing positions only (Savdhan, Vishram, Aaram Se, stationary salute) |

These are planning estimates, not measurements. Stage 2 benchmarks the real models on the real machine. Drill doesn't need 30 fps: holding a position is judged over seconds, and a quick-march pace takes 0.5 s, so 10–15 evaluations per second is enough. Cameras can still record at 25–30 fps.

### 2. Tracking 16 cadets with persistent identity

**Single-camera trackers are not enough on their own:**

| Tracker | What it adds | Problem on a drill square |
|---|---|---|
| SORT | Kalman filter + box overlap | IDs swap when cadets pass behind each other |
| DeepSORT / StrongSORT | Appearance re-identification | Every cadet wears the same uniform, so appearance barely helps |
| ByteTrack / BoT-SORT / OC-SORT | Better use of weak detections, occlusion handling | Still one camera at a time, with its own IDs |
| TransMOT / MOTR (transformers) | Learned association | Heavy, needs training data like ours, still single-camera |

**What this project does instead** (`backend/tracking/multicam_tracker.py`):

1. Every camera is calibrated once against the floor (four or more marks of known position, giving a homography from pixels to floor centimetres).
2. Each detected cadet's foot point is projected onto that shared floor. Identity lives in floor coordinates, not in any camera, so all four cameras vote for the same cadet.
3. Each projection carries its real error shape. A camera measures left-right position precisely but depth poorly, so cameras at different angles correct each other.
4. Tracks are Kalman filters with optimal (Hungarian/LAPJV) assignment. A cadet hidden from *all* cameras is re-acquired with the **same ID**. While hidden, their predicted position follows the rest of the squad, so if the squad halts, so does the prediction.
5. **Roll call:** once the squad has fallen in, names are attached by formation slot (`R1-F1` = front rank, right marker). The names then stay with the cadets through every movement.

### 3. Camera layout matters more than anything else

Simulation of a 16-cadet squad (2 ranks of 8, 70 cm interval, 100 cm between ranks) with 15% missed detections and three spectators per camera, standing for 20 s and on quick march with halt for 9 s. Reproduce with `python scripts/compare_camera_layouts.py`.

| Layout | Cameras seeing each cadet | ID switches at 6 px foot error (standing / marching) | at 10 px |
|---|---|---|---|
| **Four corners, 4.5 m poles** (recommended) | **min 2, mean 2.2** | **0 / 0–7** | 15–47 / 15–22 |
| Front, both flanks, back, 3.5 m poles | min 1, mean 1.2 | 6–34 / 19–39 | 81–107 / 54–85 |

Each number is one simulated run (four runs per cell).

**Why front + sides doesn't work for a squad:** from the front, the rear rank stands behind the front rank. From a flank, each rank is a line of people hiding each other, so a flank camera sees only the two end cadets. Most cadets end up visible to only one camera. Corner cameras look *diagonally* between ranks and files, so every cadet is seen at least twice.

**Agreed setup (four corner cameras):**
- one camera about 5 m out from each corner of the squad area, on a 4.5 m pole or a building wall, aimed at the squad's centre;
- 1080p or better at 25–30 fps;
- wired (PoE/RTSP or USB 3), so the four streams can be time-aligned.

### 4. What can and cannot be measured

| Précis requirement | Feasible? | Notes |
|---|---|---|
| Arms at sides / behind the back (Savdhan, Vishram) | Yes | Wrist/elbow/shoulder keypoints |
| Knees braced, body upright, head and chin up | Yes | Multi-view joint angles |
| Heels together, feet at 30° (Savdhan) | Approximately | Needs a pose model with heel and toe points (RTMPose-WholeBody / Halpe-26), not the 17-point COCO model used so far |
| 12″ heel / 18″ toe spacing (Vishram) | Yes, ± a few cm | Needs floor calibration (real inches, not pixels) |
| Salute: hand position, elbow, timing | Yes | |
| Turns: 90° / 180°, pivot foot, timing | Yes | Shoulder/hip direction on the floor plane over time |
| Quick march: 30″ pace, 120 paces/min; slow march: 70/min | Yes | Cadence from foot strikes, pace length from floor positions |
| Squad timing and sync ("ek–do" together) | Yes | Group-level: compare all cadets' movement times |
| Eyes front / rolling eyes, fist correctly closed, thumb position | **No** | Too small at 5–15 m; would need close-up cameras per cadet |

---

## Roadmap

| Stage | Work | Status |
|---|---|---|
| 0 | Footage inventory; ground truth marked by an instructor | Footage received and inventoried; instructor marks still needed |
| 1 | Foundation: cleanup, tests, deterministic replay, audio alignment of views | **Done** |
| 2 | Pose layer: YOLO11 and RTMPose with heels/toes, GPU/CPU, cached results | **Done**; benchmark on the RTX 50-series PC pending |
| 3 | Floor calibration and multi-camera group tracking | **Done**, tested in simulation; needs a real squad recording with four corner cameras |
| 4 | Rule engine from the précis (Savdhan, Vishram, Aaram Se, Salute) | **Done**; all instructor demonstrations pass |
| 5 | Movements: quick/slow march | Experimental (pace rate verified on synthetic data; the shared clips cannot validate it). Turns: planned |
| 6 | Desktop app (PySide6) replacing the Next.js UI | **Done**: Evaluate, Squad, Cadets, History, Calibration, Settings, PDF reports |
| 7 | Validation against instructor marks | Planned: needs cadets with known faults, marked by the instructor |

### What is still needed to finish

1. **A squad recording**: 6–16 cadets, four phones or cameras at the corners (4.5 m high if possible, landscape, 1080p), all started together with one clap. Calibrate each camera with four markers first (Calibration page).
2. **Cadets with faults**: so far only correct demonstrations exist. Cadets deliberately making known mistakes, marked by the instructor, show the system catches them and set the tolerances.
3. **Steady marching from a fixed camera** (≥ 10 s) to validate pace rate.
4. **Instructor confirmation** of the salute checks marked "standard practice".

### Known problems in the older code (being fixed stage by stage)

- Cross-camera identity in `backend/api.py` picked "the person with the widest shoulders" in each other camera. This is replaced by `backend/tracking`.
- The 17-point COCO pose model has no heel or toe points. Foot-angle rules were guessing, and gave 100% when toes were missing.
- Distances were in pixels scaled by spine length. Floor calibration was implemented but switched off.
- Camera IDs 0–2 were hard-coded (three cameras), and frames weren't time-synchronized.
- The movement sequences passed score and status in swapped order. **Fixed.**
- The cadet database (names, photos, PINs) was committed to git. **Removed from tracking**, and PINs still need hashing.

---

## Setup (developers, any OS)

Requires Python 3.11+ (3.13 tested). On Windows prefer `setup_windows.ps1` (above).

**RTX 50-series GPU (Blackwell):** needs NVIDIA driver 570 or newer and a PyTorch build for CUDA 12.8 or newer. On Windows a plain `pip install torch` installs a CPU-only build, so install PyTorch from the CUDA index first:

```bash
python -m venv backend/venv
```

```bash
backend/venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
```

```bash
backend/venv/bin/pip install -r requirements.txt
```

Run the app, the tests, or the command-line evaluation:

```bash
backend/venv/bin/python -m desktop
```

```bash
backend/venv/bin/python -m pytest
```

```bash
backend/venv/bin/python scripts/evaluate_take.py "data/footage/Drill Footages/Dataset" --all
```

Compare camera layouts (simulation):

```bash
backend/venv/bin/python scripts/compare_camera_layouts.py
```

## Repository layout

```
desktop/           desktop app (PySide6): pages, workers, overlay, PDF report
backend/
  media/           timestamped video/camera sources, audio alignment of views
  pose/            pose models (YOLO11, RTMPose with feet), named joints, cache
  drill/           features, précis rules, hold detection, evaluation, marching
  squad/           squad engine: tracking + per-cadet evaluation
  tracking/        multi-camera floor tracker (persistent IDs)
  calibration/     floor homography per camera
  store/           SQLite: cadets, sessions, results
  api.py, ...      legacy FastAPI server and modules (to be removed)
tests/             pytest suite + drill-square simulator
scripts/           evaluate_take, inventory_footage, compare_camera_layouts; legacy/ one-off rewriters
docs/              RULES.md, FOOTAGE_INVENTORY.md
web-ui/            legacy Next.js UI (replaced by desktop/)
```

## Data

Drill footage and the cadet database are **not** stored in git (`.gitignore` excludes `*.db`, video files and archives). Keep footage on the evaluation machine or a shared drive.
