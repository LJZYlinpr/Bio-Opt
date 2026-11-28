"""Serve BioOpt Studio on an authenticated loopback address."""
from contextlib import contextmanager
import fcntl
import hmac
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import secrets
import signal
from urllib.parse import urlsplit

from .controller import Controller
from .presets import builtins
from .runner import Runner


STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
QUEST_ROUTE = re.compile(r"/api/quests/([a-zA-Z0-9-]{1,64})(?:/(deploy|start|pause|resume|log))?")
PRESET_FIELDS = ("id", "title", "description", "repository", "ref", "data", "hint")
ACTIONS = {"deploy", "start", "pause", "resume"}
MAX_BODY = 16_384


@contextmanager
def exclusive_runtime(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".studio.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"A Studio process already owns {root}") from exc
        yield


def load_token(root):
    path = root / "access-token"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        path.chmod(0o600)
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(secrets.token_urlsafe(32) + "\n")
    token = path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError(f"Invalid access token file at {path}")
    return token


class StudioServer(ThreadingHTTPServer):
    def __init__(self, port, controller, presets, token):
        super().__init__(("127.0.0.1", port), Handler)
        self.controller = controller
        self.presets = presets
        self.token = token

    def allow_host(self, host):
        port = self.server_port
        return host.lower() in {f"localhost:{port}", f"127.0.0.1:{port}"}


class Handler(BaseHTTPRequestHandler):
    server_version = "BioOptStudio"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def _response(self, code, payload, content_type, *, cookie=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, code, value, *, cookie=None):
        self._response(code, json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                       "application/json; charset=utf-8", cookie=cookie)

    def _authenticate(self):
        provided = self.headers.get("Authorization", "")
        if provided.startswith("Bearer "):
            return self._match_token(provided[7:])
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return False
        cookie = cookies.get("bioopt_session")
        return cookie is not None and self._match_token(cookie.value)

    def _match_token(self, candidate):
        return isinstance(candidate, str) and hmac.compare_digest(candidate.encode("utf-8"), self.server.token.encode("ascii"))

    def _request_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError as exc:
            raise ValueError("Missing Content-Length") from exc
        if not 1 <= length <= MAX_BODY:
            raise ValueError(f"Use a JSON request between 1 and {MAX_BODY} bytes")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data

    def _dispatch(self, method):
        host = self.headers.get("Host", "")
        if not self.server.allow_host(host):
            return self._json(421, {"error": "Use the Studio loopback address"})
        if method == "POST" and self.headers.get("Origin") not in {None, f"http://{host}"}:
            return self._json(403, {"error": "Origin does not match the Studio address"})
        path = urlsplit(self.path).path
        if method == "GET" and path in STATIC:
            name, content_type = STATIC[path]
            payload = files(__package__).joinpath("static", name).read_bytes()
            return self._response(200, payload, content_type)
        if method == "GET" and path == "/api/health":
            return self._json(200, {"status": "ok", "service": "bioopt-studio"})
        if method == "POST" and path == "/api/login":
            if not self._match_token(self._request_json().get("token")):
                return self._json(401, {"error": "Invalid Studio access token"})
            cookie = f"bioopt_session={self.server.token}; Path=/; HttpOnly; SameSite=Strict"
            return self._json(200, {"ok": True}, cookie=cookie)
        if not self._authenticate():
            return self._json(401, {"error": "Studio access token required"})
        controller = self.server.controller
        if method == "GET" and path == "/api/presets":
            return self._json(200, [{key: preset[key] for key in PRESET_FIELDS if key in preset}
                                    for preset in self.server.presets.values()])
        if path == "/api/quests":
            if method == "GET":
                return self._json(200, controller.list())
            data = self._request_json()
            preset_id = data.get("preset")
            if preset_id:
                if not isinstance(preset_id, str) or preset_id not in self.server.presets:
                    raise ValueError("Unknown workload preset")
                preset = self.server.presets[preset_id]
                for key in ("repository", "ref"):
                    expected = preset.get(key)
                    if not expected:
                        continue
                    if data.get(key) not in (None, "", expected):
                        raise ValueError(f"Preset pins {key}; select a custom task to change it")
                    data[key] = expected
                if not data.get("data") and preset.get("data"):
                    data["data"] = preset["data"]
            return self._json(201, controller.create(data))
        match = QUEST_ROUTE.fullmatch(path)
        if match:
            quest, action = match.groups()
            if method == "GET" and action is None:
                return self._json(200, controller.get(quest))
            if method == "GET" and action == "log":
                return self._json(200, {"log": controller.log(quest)})
            if method == "POST" and action in ACTIONS:
                self._request_json()
                return self._json(200, controller.action(quest, action))
        return self._json(404, {"error": "Unknown endpoint"})

    def _handle(self, method):
        try:
            self._dispatch(method)
        except KeyError:
            self._json(404, {"error": "Quest not found"})
        except (TypeError, ValueError, OverflowError) as exc:
            self._json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._json(409, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            return
        except OSError as exc:
            self.log_error("Studio filesystem error: %s", exc)
            self._json(500, {"error": "Studio could not complete the filesystem operation"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def log_message(self, format, *args):
        # Avoid logging auth values, request bodies, or paths with query strings.
        if getattr(self, "path", "").startswith("/api/health") or format.startswith('"%s"'):
            return
        super().log_message(format, *args)


def serve(port: int, root: Path, codex: str, model: str | None):
    root = root.resolve()
    with exclusive_runtime(root):
        token = load_token(root)
        presets = builtins()
        controller = Controller(root, Runner(codex=codex, model=model, presets=presets))
        previous_sigterm = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            with StudioServer(port, controller, presets, token) as server:
                print(f"BioOpt Studio listening at http://127.0.0.1:{server.server_port}", flush=True)
                print(f"Access token file: {root / 'access-token'}", flush=True)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            try:
                controller.close()
            finally:
                signal.signal(signal.SIGTERM, previous_sigterm)
