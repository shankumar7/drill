"""Application settings, stored as JSON in the project's data\app folder (Windows)."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from backend.media.cameras import ROLES

APP_NAME = "DrillEval"


PROJECT_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Everything the app saves (database, settings, photos, recordings, models) lives
    in the project's ``data\app`` folder on this Windows PC, so there is one copy that
    is easy to back up. ``DRILLEVAL_HOME`` overrides it.

    On first start, data from the old location (the DrillEval folder in %APPDATA%) is copied over."""
    path = Path(os.environ.get("DRILLEVAL_HOME", PROJECT_DIR / "data" / "app"))
    if not path.exists():
        old = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
        if (old / "drill.db").exists() and "DRILLEVAL_HOME" not in os.environ:
            shutil.copytree(old, path)
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    instructor: str = ""
    unit: str = ""
    pose_model: str = "auto"  # auto | rtmpose | yolo
    yolo_weights: str = "yolo11m-pose.pt"
    device: str = "auto"  # auto | cuda | cpu
    default_height_cm: float = 172.0
    # Live cameras: view name -> device index ("0") or stream URL ("rtsp://...").
    cameras: dict[str, str] = field(default_factory=lambda: {"front": "0", "side": ""})
    paces_per_min: float = 120.0  # quick-march standard (précis LO 1.1.4 para 3)
    # Per role: clockwise rotation (0/90/180/270) and mirroring of that camera's image.
    camera_rotation: dict[str, int] = field(default_factory=dict)
    camera_mirror: dict[str, bool] = field(default_factory=dict)
    recent_takes: list[str] = field(default_factory=list)  # most recent first
    recordings_dir: str = ""  # Record page; empty = data/footage/Recordings in the project
    record_resolution: str = "1280x720"
    record_fps: int = 30
    lock_target: bool = True  # live: follow only the enrolled cadet (face + body), in every camera
    gesture_lock: bool = True  # live: the cadet to evaluate raises one hand, then the other
    use_tensorrt: bool = True  # RTMPose through TensorRT FP16 (falls back to CUDA if unavailable)
    camera_hfov: float = 70.0  # horizontal field of view of the cameras (degrees), for height measurement
    live_detect_every: int = 4  # live: run the person detector every N frames (1 = every frame)
    pass_mark: float = 80.0  # overall score needed for PASS (every check must also pass)
    rtm_mode: str = "balanced"  # RTMPose size: lightweight | balanced | performance
    lock_focus: bool = True  # cameras: autofocus off, fixed focus (see backend.media.cameras)
    focus_value: int = 0  # 0-255, 0 = far; raise it if the cadet looks blurry
    require_all_photos: bool = False  # Register cadet: refuse to save without all four photos
    # Coaching: drill cues always; a local AI model (Ollama) phrases them when available.
    coach_ai: bool = True
    coach_model: str = "qwen2.5:7b"
    coach_url: str = "http://127.0.0.1:11434"
    coach_language: str = "English"  # English | Hindi | Hinglish: the language of the whole app
    ask_language: bool = True  # ask for the language at every start, until one is made the default
    voice_model: str = "small"  # Whisper size for voice commands: base | small | medium
    voice_lock: bool = True  # obey only the enrolled instructor voice (once one is enrolled)
    voice_threshold: float = 0.35  # speaker match needed (cosine similarity)
    voice_enabled: bool = False  # listen on the microphone when the app starts

    def camera_kwargs(self, role: str) -> dict:
        return {"rotation": int(self.camera_rotation.get(role, 0)), "mirror": bool(self.camera_mirror.get(role, False))}

    def remember_take(self, path: str) -> None:
        self.recent_takes = [path] + [p for p in self.recent_takes if p != path]
        self.recent_takes = self.recent_takes[:8]

    @classmethod
    def load(cls) -> "Settings":
        path = data_dir() / "settings.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings are not an object")
        except (OSError, ValueError):
            try:
                shutil.copy2(path, path.with_suffix(".bad"))  # keep what was there; defaults are used meanwhile
            except OSError:
                pass
            return cls()
        defaults = cls()
        known = {f.name for f in fields(cls)}
        clean = {}
        for key, value in raw.items():
            if key not in known:
                continue
            want = type(getattr(defaults, key))
            if want is float and isinstance(value, int) and not isinstance(value, bool):
                value = float(value)
            if isinstance(value, want):  # a value of the wrong type falls back to its default
                clean[key] = value
        settings = cls(**clean)
        # cameras saved under a role that is no longer used (back, corner) are not opened
        settings.cameras = {role: dev for role, dev in settings.cameras.items() if role in ROLES and isinstance(dev, str)}
        settings.camera_rotation = {k: v for k, v in settings.camera_rotation.items()
                                    if type(v) is int and v in (0, 90, 180, 270)}
        settings.camera_mirror = {k: v for k, v in settings.camera_mirror.items() if isinstance(v, bool)}
        if settings.record_resolution not in ("640x480", "1280x720", "1920x1080"):
            settings.record_resolution = defaults.record_resolution
        settings.apply()
        return settings

    def save(self) -> None:
        path = data_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(path)  # never leaves a half-written settings file
        self.apply()

    def apply(self) -> None:
        """Push settings that the evaluation engine reads at run time."""
        from backend.drill import evaluator

        evaluator.PASS_MARK = float(self.pass_mark)
        from backend.media.cameras import set_focus

        set_focus(self.lock_focus, self.focus_value)

    def estimator_kwargs(self) -> dict:
        kwargs: dict = {"weights": self.yolo_weights}
        if self.device != "auto":
            kwargs["device"] = self.device
        kwargs["mode"] = self.rtm_mode
        kwargs["tensorrt"] = self.use_tensorrt
        kwargs["trt_cache"] = str(data_dir() / "models" / "trt_cache")
        return kwargs
