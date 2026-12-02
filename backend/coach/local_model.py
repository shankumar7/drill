"""Client for a language model running locally on this PC through Ollama.

Ollama (https://ollama.com) serves models on http://127.0.0.1:11434 and uses the
NVIDIA GPU. Nothing leaves the PC. Only the standard library is used, so the app
has no extra dependency and works normally when Ollama is not installed.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b"  # ~4.7 GB; fits beside the pose model in 12 GB of GPU memory


class LocalModel:
    def __init__(self, name: str = DEFAULT_MODEL, url: str = DEFAULT_URL, timeout_s: float = 90.0) -> None:
        self.name = name
        self.url = url.rstrip("/")
        self.timeout_s = timeout_s

    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url + path, data=data, headers={"Content-Type": "application/json"}, method="POST" if data else "GET"
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def installed_models(self) -> list[str]:
        """Models Ollama has downloaded ([] if Ollama is not running)."""
        try:
            return [m["name"] for m in self._request("/api/tags", timeout=2.0).get("models", [])]
        except (OSError, ValueError, urllib.error.URLError):
            return []

    def status(self) -> tuple[bool, str]:
        """(ready, message) for the Settings page."""
        try:
            tags = self._request("/api/tags", timeout=2.0)
        except (OSError, ValueError, urllib.error.URLError):
            return False, "Ollama is not running (install it from ollama.com, or run start_ai_coach.ps1)."
        names = [m["name"] for m in tags.get("models", [])]
        wanted = self.name if ":" in self.name else self.name + ":latest"
        if wanted not in names:
            have = ", ".join(names) or "none"
            return False, f"Model {self.name} is not downloaded (installed: {have}). Run: ollama pull {self.name}"
        return True, f"Ready: {self.name} on this PC"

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
