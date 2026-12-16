"""Client for a language model running locally on this PC through Ollama.

Ollama (https://ollama.com) serves models on http://127.0.0.1:11434 and uses the
NVIDIA GPU. Nothing leaves the PC. Only the standard library is used, so the app
has no extra dependency and works normally when Ollama is not installed.
"""

from __future__ import annotations

from backend.i18n import t as tr
import ipaddress
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b"  # ~4.7 GB; fits beside the pose model in 12 GB of GPU memory

# start_ai_coach.ps1 puts a portable Ollama here and its models under data\ollama.
PROJECT_DIR = Path(__file__).resolve().parents[2]
PORTABLE_EXE = PROJECT_DIR / "tools" / "ollama" / "ollama.exe"
MODELS_DIR = PROJECT_DIR / "data" / "ollama" / "models"


_started: subprocess.Popen | None = None  # the Ollama server this app started, if any


def stop_started_server() -> None:
    """Stop the Ollama server the app started, freeing the GPU memory the model holds.

    An Ollama the user runs themselves (installed app, own terminal) is left alone."""
    global _started
    proc, _started = _started, None
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _installed_exe() -> Path | None:
    """The portable Ollama of this project, else a normal Ollama installation."""
    if PORTABLE_EXE.exists():
        return PORTABLE_EXE
    normal = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return normal if normal.exists() else None


def is_local(url: str) -> bool:
    """Only an address on this PC: evaluation facts must never leave it."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
        return parts.scheme in ("http", "https") and (host == "localhost" or ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return False


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a system proxy


class LocalModel:
    def __init__(self, name: str = DEFAULT_MODEL, url: str = DEFAULT_URL, timeout_s: float = 90.0) -> None:
        self.name = name
        self.url = url.rstrip("/")
        self.timeout_s = timeout_s

    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        if not is_local(self.url):
            raise ValueError("the AI coach address must be on this PC (127.0.0.1 or localhost)")
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url + path, data=data, headers={"Content-Type": "application/json"}, method="POST" if data else "GET"
        )
        with _DIRECT.open(req, timeout=timeout or self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def installed_models(self) -> list[str]:
        """Models Ollama has downloaded ([] if Ollama is not running)."""
        try:
            return [m["name"] for m in self._request("/api/tags", timeout=2.0).get("models", [])]
        except (OSError, ValueError, urllib.error.URLError):
            return []

    def _running(self) -> bool:
        try:
            self._request("/api/tags", timeout=1.5)
            return True
        except (OSError, ValueError, urllib.error.URLError):
            return False

    def ensure_running(self, wait_s: float = 20.0) -> bool:
        """Start Ollama in the background (hidden) if it is installed but not running."""
        if self._running():
            return True
        exe = _installed_exe()
        if exe is None or not is_local(self.url):
            return False
        env = dict(os.environ)
        if exe == PORTABLE_EXE:
            env["OLLAMA_MODELS"] = str(MODELS_DIR)
        # A hidden console, which the server's own helpers inherit. (Not DETACHED_PROCESS: that
        # leaves the server with no console, so every helper it starts opens a visible window.)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        global _started
        _started = subprocess.Popen(
            [str(exe), "serve"], env=env, creationflags=flags, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if self._running():
                return True
        return False

    def status(self) -> tuple[bool, str]:
        """(ready, message) for the Settings page."""
        try:
            tags = self._request("/api/tags", timeout=2.0)
        except (OSError, ValueError, urllib.error.URLError):
            if _installed_exe() is None:
                return False, tr("The AI coach is not set up yet: run start_ai_coach.ps1 once.")
            return False, tr("Ollama is installed but did not start; try Test AI coach again.")
        names = [m["name"] for m in tags.get("models", [])]
        wanted = self.name if ":" in self.name else self.name + ":latest"
        if wanted not in names:
            have = ", ".join(names) or "none"
            return False, tr("Model {0} is not downloaded (installed: {1}). Run: ollama pull {0}", self.name, have)
        return True, tr("Ready: {0} on this PC", self.name)

    def warm(self) -> None:
        """Load the model into GPU memory now, so the first coaching is quick."""
        self._request("/api/generate", {"model": self.name, "prompt": "", "keep_alive": "10m"}, timeout=180.0)

    def chat_json(self, messages: list[dict], schema: dict) -> dict:
        """One chat turn whose answer must follow ``schema`` (Ollama structured output)."""
        reply = self._request(
            "/api/chat",
            {
                "model": self.name,
                "messages": messages,
                "stream": False,
                "format": schema,
                "keep_alive": "10m",  # stay loaded between cadets, then free the GPU
                "options": {"temperature": 0.2, "num_ctx": 4096},
            },
        )
        return json.loads(reply["message"]["content"])
