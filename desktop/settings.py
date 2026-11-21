"""Application settings, stored as JSON in the user's application-data folder."""

from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP_NAME = "DrillEval"


def data_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif platform.system() == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = Path(os.environ.get("DRILLEVAL_HOME", base / APP_NAME))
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
    cameras: dict[str, str] = field(default_factory=lambda: {"front": "0", "side": "", "back": "", "corner": ""})
    pass_mark: float = 80.0
    paces_per_min: float = 120.0  # quick-march standard (précis LO 1.1.4 para 3)

    @classmethod
    def load(cls) -> "Settings":
        path = data_dir() / "settings.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        (data_dir() / "settings.json").write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def estimator_kwargs(self) -> dict:
        kwargs: dict = {"weights": self.yolo_weights}
        if self.device != "auto":
            kwargs["device"] = self.device
        return kwargs
