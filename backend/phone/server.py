"""The PC side of the phone app (``android/``).

The phone is only camera and screen: it posts JPEG frames, the PC runs the pose
model and the rules, and every reply carries the latest skeleton and result.

    GET  /hello     drills and cadets to choose from
    GET  /state     what to show
    POST /frame     one JPEG frame -> state
    POST /command   {"name": "start" | "stop" | "save", ...} -> state

Every request needs the pairing code shown on the PC (header ``X-Code``). The
traffic is plain HTTP: use it on a trusted network only.
"""

from __future__ import annotations

import hmac
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

import cv2
import numpy as np

from backend.media.sources import Frame

PORT = 8765
MAX_BODY = 2_000_000  # bytes; a 960 px JPEG is about 100 kB
PROTOCOL = 1  # raise when the phone app must change with the PC
MAX_WRONG_CODES = 20  # then nothing is answered until the server is started again


class PhoneSource:
    """What the live worker reads instead of a camera (same calls as LiveCameraSource)."""

    STALL_S = 3.0

    def __init__(self, view: str, clock_start: float, on_frame: Callable[[], None] | None = None) -> None:
        self.view, self.clock_start, self.on_frame = view, clock_start, on_frame
        self._lock = threading.Lock()
        self._latest: Frame | None = None
        self._last_ok = 0.0
        self._index = 0
        self.closed = False

    def push(self, image: np.ndarray) -> None:
        with self._lock:
            now = time.monotonic()
            self._last_ok = now
            self._latest = Frame(self.view, self._index, now - self.clock_start, image)
            self._index += 1
        if self.on_frame is not None:
            self.on_frame()

    def latest(self) -> Frame | None:
        with self._lock:
            frame, self._latest = self._latest, None
        return frame

    @property
    def online(self) -> bool:
        return time.monotonic() - self._last_ok < self.STALL_S

    def close(self) -> None:
        self.closed = True


class PhoneHub:
    """Shared between the request threads, the live worker and the window."""

    def __init__(self, on_command: Callable[[dict], None] | None = None) -> None:
        self.on_command = on_command or (lambda command: None)
        self._lock = threading.Lock()
        self._source: PhoneSource | None = None
        self._catalogue: dict = {"protocol": PROTOCOL, "drills": [], "cadets": [], "labels": {}}
        self._state: dict = {}
        self._bones: list = []
        self.last_frame = 0.0

    def source(self, view: str, clock_start: float, on_frame: Callable[[], None] | None = None) -> PhoneSource:
        with self._lock:
            self._source = PhoneSource(view, clock_start, on_frame)
            return self._source

    def push_jpeg(self, data: bytes) -> bool:
        if not data:
            return False
        try:
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        except cv2.error:
            return False
        if image is None:
            return False
        self.last_frame = time.monotonic()
        source = self._source
        if source is not None and not source.closed:
            source.push(image)
        return True

    def set_catalogue(self, drills: list, cadets: list, labels: dict | None = None) -> None:
        """``labels``: the phone's own texts in the PC's language."""
        with self._lock:
            self._catalogue = {"protocol": PROTOCOL, "drills": drills, "cadets": cadets, "labels": labels or {}}

    def set_state(self, state: dict) -> None:
        with self._lock:
            self._state = dict(state)

    def set_bones(self, bones: list) -> None:
        """Skeleton lines [x1, y1, x2, y2, "#rrggbb"], in fractions of the frame."""
        with self._lock:
            self._bones = bones

    def catalogue(self) -> dict:
        with self._lock:
            return dict(self._catalogue)

    def state(self) -> dict:
        with self._lock:
            return {**self._state, "bones": self._bones if self._state.get("live") else []}


class _Handler(BaseHTTPRequestHandler):
    timeout = 15
    server: "_Server"

    def log_message(self, *args) -> None:  # the request log would hold nothing useful
        pass

    def _reply(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        return self.rfile.read(length) if 0 <= length <= MAX_BODY else None

    def _allowed(self) -> bool:
        owner = self.server.owner
        if owner.wrong_codes >= MAX_WRONG_CODES:
            self._reply(403, {"error": "Too many wrong codes. Turn the phone camera off and on again on the PC."})
            return False
        if hmac.compare_digest(self.headers.get("X-Code", "").encode(), owner.code.encode()):
            return True
        owner.wrong_codes += 1
        self._reply(401, {"error": "Wrong code"})
        return False

    def do_GET(self) -> None:  # noqa: N802
        if not self._allowed():
            return
        hub = self.server.owner.hub
        if self.path == "/hello":
            self._reply(200, hub.catalogue())
        elif self.path == "/state":
            self._reply(200, hub.state())
        else:
            self._reply(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        # On Windows closing a socket with an unread body can reset the connection
        # before the phone receives the 401. Read only the bounded request bytes.
        body = self._body()
        if not self._allowed():
            return
        hub = self.server.owner.hub
        if body is None:
            self._reply(413, {"error": "Too large"})
        elif self.path == "/frame":
            if hub.push_jpeg(body):
                self._reply(200, hub.state())
            else:
                self._reply(400, {"error": "Not a picture"})
        elif self.path == "/command":
            try:
                command = json.loads(body)
                if command.get("name") not in ("start", "stop", "save"):
                    raise ValueError
            except (ValueError, AttributeError):
                self._reply(400, {"error": "Unknown command"})
                return
            hub.on_command(command)
            self._reply(200, hub.state())
        else:
            self._reply(404, {"error": "Not found"})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows reuse would let a second program take the port
    owner: "PhoneServer"


class PhoneServer:
    """Listens on the local network while running; a new pairing code every time."""

    def __init__(self, hub: PhoneHub, port: int = PORT, host: str = "0.0.0.0") -> None:
        self.hub = hub
        self.code = f"{secrets.randbelow(1_000_000):06d}"
        self.wrong_codes = 0
        self._server = _Server((host, port), _Handler)
        self._server.owner = self
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, name="phone-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5.0)


def lan_addresses() -> list[str]:
    """This PC's addresses on its networks, the one with the default route first."""
    found: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))  # sends nothing: only picks the outgoing interface
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for i, a in enumerate(found) if a not in found[:i] and not a.startswith(("127.", "169.254."))]
