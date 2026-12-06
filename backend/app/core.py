import asyncio
import hashlib
import json
import logging
import re
import sqlite3
import time
import uuid
from contextlib import suppress
from datetime import datetime, timezone

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse

LOGGER = logging.getLogger("scrapetx.api")
MAX_REQUEST = 12 * 1024 * 1024
TOKEN = re.compile(r"[a-f0-9]{64}\Z")
LOCAL_ORIGIN = re.compile(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?\Z")
PAID = re.compile(r"/api/ai/(?:generate|evidence)/?\Z", re.I)
SCIENTIFIC = re.compile(r"/api/scientific/(?:reports|jobs/[a-f0-9]{64}/(?:figures|intelligence|retry))/?\Z")
STATISTICS = re.compile(r"/api/scientific/statistics/[a-f0-9]{64}/analyses(?:/[a-f0-9]{64}/interpret)?/?\Z")
KNOWLEDGE_GRAPH = re.compile(r"/api/scientific/knowledge-graph/[a-f0-9]{64}/versions(?:/[a-f0-9]{64}/research)?/?\Z")
LAB_ASSISTANT = re.compile(r"/api/lab/projects/[a-z0-9_-]{1,128}/records/[a-f0-9]{32}/assistant/?\Z", re.I)
RESEARCH_SESSION = re.compile(r"/api/research-sessions/[a-z0-9_-]{1,128}(?:/[a-f0-9]{64}/resume)?/?\Z", re.I)
SECURITY_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"strict-origin-when-cross-origin",
    b"permissions-policy": b"camera=(), geolocation=()",
}


def configure_logging():
    for name in ("scrapetx.api", "scrapetx.ai", "scrapetx.beta"):
        logger = logging.getLogger(name)
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
            logger.propagate = False
        logger.setLevel(logging.INFO)


class APIError(Exception):
    def __init__(self, status, message, code=None, *, retryable=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.retryable = retryable

    def response(self):
        data = {"error": str(self)}
        if self.code:
            data["code"] = self.code
        if self.retryable is not None:
            data["retryable"] = self.retryable
        return JSONResponse(data, self.status)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sha256(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def workspace_token(request: Request):
    headers = request.headers.getlist("x-workspace-token")
    if len(headers) != 1 or not TOKEN.fullmatch(headers[0]):
        raise APIError(401, "A valid browser workspace token is required. Refresh the application.")
    return headers[0]


def js_length(value):
    return len(value.encode("utf-16-le", errors="surrogatepass")) // 2


def compact_json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8", errors="backslashreplace")


async def request_bytes(request, limit=MAX_REQUEST):
    headers = request.headers.getlist("content-length")
    if len(headers) > 1 or (headers and (not headers[0].isascii() or not headers[0].isdecimal())):
        raise APIError(400, "Invalid request body length.")
    if headers and (len(headers[0]) > 20 or int(headers[0]) > limit):
        raise APIError(413, "Request body is too large.")
    data = bytearray()
    try:
        async with asyncio.timeout(25):
            async for chunk in request.stream():
                if len(data) + len(chunk) > limit:
                    raise APIError(413, "Request body is too large.")
                data.extend(chunk)
    except TimeoutError as exc:
        raise APIError(408, "Request body timed out.") from exc
    except ClientDisconnect as exc:
        raise APIError(499, "Request was cancelled.") from exc
    return bytes(data)


def invalid_literal(_value):
    raise ValueError("Invalid JSON number.")


async def request_json(request, limit=2 * 1024 * 1024):
    content = await request_bytes(request, limit)
    if not content:
        return {}
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise APIError(415, "Send an application/json request body.")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise APIError(415, "Compressed JSON request bodies are unsupported.")
    try:
        return json.loads(content.decode("utf-8-sig"), parse_constant=invalid_literal)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise APIError(400, "Send a valid JSON request body.") from exc


async def while_connected(request, work):
    """Cancel an upstream operation if its caller disconnects after sending the body."""
    async def disconnected():
        while True:
            if (await request.receive())["type"] == "http.disconnect":
                return

    outgoing = asyncio.create_task(work)
    watcher = asyncio.create_task(disconnected())
    try:
        finished, _ = await asyncio.wait({outgoing, watcher}, return_when=asyncio.FIRST_COMPLETED)
        if outgoing in finished:
            return outgoing.result()
        raise APIError(499, "Request was cancelled.")
    finally:
        for task in (outgoing, watcher):
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


class PublicBoundary:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings
        self.windows = {}
        self.prune_at = 0

    def admit(self, key, paid, time_now):
        if time_now >= self.prune_at:
            self.windows = {k: v for k, v in self.windows.items() if v[0] > time_now}
            self.prune_at = time_now + 60
        if len(self.windows) >= 12000 and key not in self.windows:
            return False
        expires, count = self.windows.get(key, (0, 0))
        if expires <= time_now:
            expires, count = time_now + (3600 if paid else 60), 0
        self.windows[key] = (expires, count + 1)
        return count < (30 if paid else 300)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = scope["path"]
        api = path.lower() == "/api" or path.lower().startswith("/api/")
        request_id = uuid.uuid4().hex
        started = time.monotonic()
        response_started = False

        async def guarded_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                headers = list(message["headers"])
                present = {name.lower() for name, _ in headers}
                headers.extend((key, value) for key, value in SECURITY_HEADERS.items() if key not in present)
                headers.append((b"x-request-id", request_id.encode()))
                if api and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
                if api and (self.settings.production or message["status"] >= 400):
                    category = path.lower().split("/")[2:3]
                    known = {"ai", "papers", "records", "config", "health", "scientific", "library", "discovery", "export", "research-sessions"}
                    family = category[0] if category and category[0] in known else "other"
                    LOGGER.info(json.dumps({"event": "api_request", "id": request_id, "family": family,
                                            "method": request.method, "status": message["status"],
                                            "ms": round((time.monotonic() - started) * 1000, 2)}))
            await send(message)

        if api:
            origins = request.headers.getlist("origin")
            same = self.settings.app_origin or f"{scope.get('scheme', 'http')}://{request.headers.get('host', '')}"
            if len(origins) > 1 or origins and origins[0] != same and not (
                not self.settings.production and LOCAL_ORIGIN.fullmatch(origins[0])
            ):
                await APIError(403, "Requests must come from this application’s origin.").response()(scope, receive, guarded_send)
                return
            paid = bool(PAID.fullmatch(path))
            lab_assistant = request.method == "POST" and bool(LAB_ASSISTANT.fullmatch(path))
            science = request.method == "POST" and bool(SCIENTIFIC.fullmatch(path))
            statistics = request.method == "POST" and bool(STATISTICS.fullmatch(path))
            graph = request.method == "POST" and bool(KNOWLEDGE_GRAPH.fullmatch(path))
            session = request.method == "POST" and bool(RESEARCH_SESSION.fullmatch(path))
            peer = request.client.host if request.client else "local"
            family = ("ai" if paid or lab_assistant else "science" if science or graph else "statistics" if statistics
                      else "research-session" if session else "research")
            if not self.admit((peer, family), paid or science or statistics or graph or lab_assistant or session, started):
                await APIError(429, "Request limit reached. Please wait before trying again.").response()(scope, receive, guarded_send)
                return
        try:
            await self.app(scope, receive, guarded_send)
        except Exception as exc:
            LOGGER.error(json.dumps({"event": "request_failed", "id": request_id, "type": type(exc).__name__}))
            if response_started:
                raise RuntimeError("Response stream interrupted.") from None
            if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower():
                failure = APIError(503, "Workspace storage is busy. Please retry.")
            else:
                failure = APIError(500, "Unable to complete this request. Please retry.")
            await failure.response()(scope, receive, guarded_send)
