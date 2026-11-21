# Military Drill Evaluation System

Automatic evaluation of foot drill for a **squad of cadets**. One computer with four cameras tracks every cadet with a persistent identity and scores each cadet's drill against the drill précis (*Drill Précis, Terminal Behaviour: NH Course*).

> **Status: under active rebuild.** The multi-camera group tracker is new and tested in simulation. The pose model, rule engine and operator app are being rebuilt in stages (see [Roadmap](#roadmap)). The older single-cadet code (`backend/api.py`, `web-ui/`, `main_gui.py`) still works but will be replaced.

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
| 0 | Footage inventory, a ground-truth set marked by an instructor | In progress: footage received (single-cadet front/side/back takes of each drill) |
| 1 | Foundation: repo cleanup, tests, deterministic replay of recorded 4-camera footage | Started (cleanup, tests, bug fixes done) |
| 2 | Pose model with heel/toe keypoints, GPU (TensorRT) and CPU (OpenVINO) builds, benchmark on the target machine | Planned |
| 3 | Multi-camera calibration and group tracking | **Tracker done and tested in simulation**; calibration tool and real-footage validation next |
| 4 | Rule engine rewritten from the précis: real units, each rule cites its paragraph, "cannot judge from this view" instead of guessing | Planned: Savdhan, Vishram, Aaram Se, stationary salute first |
| 5 | Movements: turns, quick/slow march, marching salutes | Planned |
| 6 | Desktop operator app (PySide6/Qt) replacing the Next.js browser UI, cadet records, PDF reports | Planned |
| 7 | Validation against instructor marks: an accuracy report | Planned |

### Known problems in the older code (being fixed stage by stage)

- Cross-camera identity in `backend/api.py` picked "the person with the widest shoulders" in each other camera. This is replaced by `backend/tracking`.
- The 17-point COCO pose model has no heel or toe points. Foot-angle rules were guessing, and gave 100% when toes were missing.
- Distances were in pixels scaled by spine length. Floor calibration was implemented but switched off.
- Camera IDs 0–2 were hard-coded (three cameras), and frames weren't time-synchronized.
- The movement sequences passed score and status in swapped order. **Fixed.**
- The cadet database (names, photos, PINs) was committed to git. **Removed from tracking**, and PINs still need hashing.

---

## Setup

Requires Python 3.11+ (3.13 tested). Node.js 22 only for the legacy web UI.

**RTX 50-series GPU (Blackwell):** needs NVIDIA driver 570 or newer and a PyTorch build for CUDA 12.8 or newer. Older CUDA builds don't support these cards. On Windows, a plain `pip install torch` installs a CPU-only build, so install PyTorch from the CUDA index **first**, then the rest.

```bash
python -m venv backend/venv
```

Linux/macOS:

```bash
backend/venv/bin/pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
backend\venv\Scripts\pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
backend\venv\Scripts\pip install -r requirements.txt
```

Check that the GPU is used (should print `True` and the card's name):

```powershell
backend\venv\Scripts\python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Run the tests:

```bash
backend/venv/bin/python -m pytest
```

Compare camera layouts (simulation):

```bash
backend/venv/bin/python scripts/compare_camera_layouts.py
```

Legacy app (single cadet, browser UI): on Windows run `start.ps1`; elsewhere start `backend/api.py`, then run `npm run dev` in `web-ui/`.

## Repository layout

```
backend/
  tracking/        multi-camera group tracker (new)
  calibration/     floor homography per camera
  evaluation/      drill rules and movement sequences
  inference/       pose / segmentation models
  api.py           legacy FastAPI server for the web UI
tests/             pytest suite + drill-square simulator (tests/drill_sim.py)
scripts/           analysis and check scripts; scripts/legacy = one-off code rewriters
web-ui/            legacy Next.js UI (to be replaced by a desktop app)
```

## Data

Drill footage and the cadet database are **not** stored in git (`.gitignore` excludes `*.db`, video files and archives). Keep footage on the evaluation machine or a shared drive.
