import asyncio
import json
import logging
import re
import shutil
import time
from collections import Counter
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..config import origin
from ..core import APIError, MAX_REQUEST, TOKEN, request_bytes, request_json, sha256
from .auth import INVALID, OTP, SupabaseAuth
from .store import BetaStore, DEFAULTS, IDENTITY, MAXIMUM, MiB, email_address, exceeded

COOKIE = "__Host-scrapetx-beta"
SCOPE_HEADER = b"x-scrapetx-practice"
OWNER_HEADER = b"x-scrapetx-workspace-hash"
WORKSPACE_HEADER = b"x-workspace-token"
OWNER = ContextVar("beta_workspace_owner", default="")
WRITE = {"POST", "PUT", "PATCH", "DELETE"}
UPLOAD = re.compile(r"/api/(?:scientific/documents|docking/jobs|scientific/statistics/[a-f0-9]{64}/datasets)\Z")
SESSION = re.compile(r"/api/research-sessions/[a-z0-9_-]{1,128}(?:/[a-f0-9]{64}/resume)?\Z")
DISABLED = ("/api/library-sync/mendeley", "/api/integrations/mcp")
FILE_FIELDS = ("receptor", "ligand")
LOGGER = logging.getLogger("scrapetx.beta")
AUTH_FAILURE_DELAY = .35


def beta_enabled(settings):
    return settings.values.get("SCRAPETX_BETA_ENABLED") == "1"


def validate_beta(settings):
    if not beta_enabled(settings):
        return
    values = settings.values
    if not settings.production or not origin(settings.app_origin, public_https=True).startswith("https://"):
        raise ValueError("Private beta requires an exact HTTPS application origin and production mode.")
    if (not settings.legacy_origin or any(values.get(key) != "1" for key in (
        "SCRAPETX_PYTHON_AI", "SCRAPETX_PYTHON_CONNECTIONS", "SCRAPETX_PYTHON_MOLECULES", "SCRAPETX_PYTHON_SCIENCE",
        "SCRAPETX_PYTHON_DOCKING"
    ))):
        raise ValueError("Private beta requires the metered Python gateway and private compatibility service.")
    url, publishable = settings.supabase
    secret = values.get("SCIENTIFIC_SUPABASE_SECRET_KEY", "")
    if (not url or not publishable or not secret or publishable == secret
            or values.get("SCIENTIFIC_STORAGE") != "supabase"
            or not TOKEN.fullmatch(values.get("SCRAPETX_BETA_SECRET", ""))):
        raise ValueError("Private beta requires dedicated Supabase credentials and a separate 32-byte workspace secret.")
    if values.get("AI_API_KEY") and values.get("AI_PROVIDER") != "google":
        raise ValueError("Private beta meters the native Gemini provider. Use that provider or leave AI off.")
    if values.get("MCP_SERVERS") not in {"", "{}", "[]", None}:
        raise ValueError("Custom MCP connections require a separate beta security review.")


def file_sizes(path, raw):
    if not UPLOAD.fullmatch(path):
        return 0, 0, False
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return 0, 0, False  # The original endpoint reports its validation error.
    if not isinstance(body, dict):
        return 0, 0, False

    def binary(value):
        if isinstance(value, str):
            return max(0, len(value) * 3 // 4 - min(2, len(value) - len(value.rstrip("="))))
        return 0

    if path.endswith("/documents"):
        files = body.get("files")
        if isinstance(files, list):
            return len(files), sum(binary(item.get("data")) for item in files if isinstance(item, dict)), True
        return (1, 8_000_000, False) if body.get("pmcid") else (0, 0, False)
    if path.endswith("/datasets"):
        return (1, binary(body.get("data")), True) if body.get("source") == "upload" else (0, 0, False)
    files = [body.get(field) for field in FILE_FIELDS]
    return len([item for item in files if isinstance(item, dict)]), sum(
        len(item.get("text", "").encode("utf-8", errors="replace")) for item in files
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ), True


class Beta:
    def __init__(self, settings, services):
        self.settings, self.services = settings, services
        values = settings.values
        host, public = settings.supabase
        self.auth = SupabaseAuth(host, public, values["SCIENTIFIC_SUPABASE_SECRET_KEY"], services)
        try:
            defaults = json.loads(values.get("SCRAPETX_BETA_LIMITS") or "{}")
            if (not isinstance(defaults, dict) or any(key not in DEFAULTS or type(value) is not int
                                                      or not 0 <= value <= MAXIMUM[key] for key, value in defaults.items())):
                raise ValueError
            admins = {email_address(item) for item in values.get("SCRAPETX_BETA_ADMINS", "").split(",") if item.strip()}
            if not admins or len(admins) > 5:
                raise ValueError
        except (APIError, ValueError) as error:
            raise ValueError("Set one to five beta operators and valid usage limits.") from error
        self.root = settings.root / ".data"
        self.store = BetaStore(self.root / "beta-control.sqlite", values["SCRAPETX_BETA_SECRET"], admins, defaults)
        self.safe_storage = False
        self.disk_floor = 512 * MiB
        try:
            self.disk_floor = max(64, min(4096, int(values.get("SCRAPETX_BETA_FREE_MIB", 512)))) * MiB
        except ValueError as error:
            raise ValueError("Set a numeric private beta disk floor.") from error
        self.supabase_host = urlsplit(host).hostname
        self.private_hosts = {self.supabase_host, "legacy", "backend", "scientific-service"}
        self.probe_lock = asyncio.Lock()
        self.job_admission = asyncio.Lock()
        self.archives = asyncio.Semaphore(1)
        self.writes = asyncio.Semaphore(6)
        self.email_sends = asyncio.Semaphore(4)
        self.queues = ()
        self.probed_at = 0

    async def start(self):
        await self.store.start()
        await self.store.reconcile_roles()
        await self.storage_ready()

    async def health(self, science):
        database, processor, compatibility = await asyncio.gather(self.storage_ready(), science.status(),
                                                                   science.delegate_ready())
        return {"database": database, "scientific": processor["ready"], "compatibility": compatibility,
                "freeBytes": shutil.disk_usage(self.root).free}

    async def storage_ready(self):
        # Verify privileges without selecting or sending any document data.
        async with self.probe_lock:
            if self.probed_at and self.probed_at + 30 > self.store.now:
                return self.safe_storage
            url, public = self.settings.supabase
            path = url + "/rest/v1/zntx_records"
            try:
                browser, server = await asyncio.gather(*[
                    self.services.get(path, params={"select": "id", "limit": 0},
                                      headers={"apikey": key, **({"Authorization": "Bearer " + key}
                                                if elevated and not key.startswith("sb_secret_") else {})},
                                      timeout=4, follow_redirects=False)
                    for key, elevated in ((public, False), (self.auth.secret, True))
                ])
                self.safe_storage = browser.status_code in {401, 403, 404} and server.is_success
                # GoTrue settings are public. Refuse project configurations permitting direct signup.
                auth_settings = await self.services.get(url + "/auth/v1/settings", headers={"apikey": public},
                                                        timeout=4, follow_redirects=False)
                self.safe_storage = self.safe_storage and auth_settings.is_success and bool(
                    auth_settings.json().get("disable_signup") is True)
            except (httpx.HTTPError, ValueError, AttributeError):
                self.safe_storage = False
            self.probed_at = self.store.now
            return self.safe_storage

    async def require_owner(self, owner=None):
        return await self.store.account_for(owner or OWNER.get())

    async def on_external(self, request):
        if request.url.host in self.private_hosts or request.url.host == "generativelanguage.googleapis.com":
            return
        account = await self.require_owner()
        await self.store.charge(account, {"externalDaily": 1})

    async def on_external_response(self, response):
        if response.is_error and response.url.host not in self.private_hosts | {"generativelanguage.googleapis.com"}:
            LOGGER.info('{"event":"provider_rejected","family":"public-source","status":%d}', response.status_code)

    async def external(self, owner):
        await self.store.charge(await self.require_owner(owner), {"externalDaily": 1})

    async def science_capacity(self, owner):
        account = await self.require_owner(owner)
        scopes, limits = await asyncio.gather(self.store.scopes(account), self.store.limit_values())
        owners = {scope["owner"] for scope in scopes}
        rows = await asyncio.gather(*(queue.usage() for queue in self.queues))
        if sum(row["workspace_hash"] in owners and row["status"] in {"queued", "running"}
               for queue in rows for row in queue) >= limits["scienceActive"]:
            raise exceeded("scienceActive")

    async def operational_status(self, science, docking):
        health, usage, *queue_rows = await asyncio.gather(self.health(science), self.store.usage(),
            *(queue.usage() for queue in self.queues), docking.status_counts(), return_exceptions=True)
        if isinstance(health, Exception) or isinstance(usage, Exception):
            raise APIError(503, "The private beta operation check is unavailable.")
        statuses = ("queued", "running", "completed", "failed", "cancelled")
        queues = {}
        labels = ("scientific", "research_sessions")[:len(self.queues)] + ("docking",)
        for name, rows in zip(labels, queue_rows, strict=True):
            counts = Counter(row.get("status") for row in rows) if isinstance(rows, list) else rows
            queues[name] = {status: counts.get(status, 0) for status in statuses} if isinstance(counts, dict) else None
        return {"health": health, "queues": queues, "freeFloorBytes": self.disk_floor,
                "usage": {key: usage[key] for key in ("from", "counts", "gemini")}}

    async def admit_request(self, account, path, request):
        if request.method not in WRITE:
            if path in {"/api/papers", "/api/source-pdf", "/api/library-sync/mendeley/callback"}:
                await self.store.charge(account, {"storageBytes": 4096} if path == "/api/papers" else {"externalDaily": 1})
            return None
        # Request replay preserves the underlying disconnect signal used by providers and workers.
        raw = await request_bytes(request, MAX_REQUEST)
        uploads, bytes_used, uploaded = file_sizes(path, raw) if request.method == "POST" else (0, 0, False)
        if path == "/api/docking/jobs" and not uploads:
            uploads = 1
        spending = {}
        if request.method in {"POST", "PUT", "PATCH"} and not path.startswith(("/api/ai/", "/api/export/")):
            if shutil.disk_usage(self.root).free < self.disk_floor:
                raise APIError(503, "Beta storage is low. Contact the coordinator before starting more work.", "BETA_DISK_LOW")
            spending["storageBytes"] = max(len(raw), bytes_used) + 1024
        if request.method == "POST" and SESSION.fullmatch(path):
            spending["researchDaily"] = 1
        if request.method == "POST" and path == "/api/docking/jobs":
            spending["dockingDaily"] = 1
        if uploads:
            spending["uploadsDaily"] = uploads
        if spending:
            # Acquired public XML has a bounded reservation, distinct from a browser-uploaded file.
            await self.store.charge(account, spending, file_bytes=bytes_used if uploaded else 0)
        return raw

    @staticmethod
    def clear_cookie(response):
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
        return response

    async def deliver_code(self, email):
        if self.email_sends.locked():
            LOGGER.info('{"event":"beta_email_busy"}')
            return
        async with self.email_sends:
            if not await self.store.allow_contact(email):
                return
            try:
                await self.auth.send(email)
            except APIError:
                LOGGER.info('{"event":"beta_email_unavailable"}')

    async def verify_address(self, email, code):
        if not isinstance(code, str) or not OTP.fullmatch(code.strip()):
            raise APIError(400, "Enter the six-digit code from your email.")
        started = time.monotonic()
        try:
            mode = "email" if await self.store.approved(email, "email") else "invite"
            if not await self.store.approved(email, mode):
                raise APIError(401, INVALID)
            try:
                identity = await self.auth.verify(email, code, mode)
            except APIError as error:
                # Recover a completed email verification if creating the app session was interrupted.
                if mode != "invite" or error.status != 401:
                    raise
                identity = await self.auth.verify(email, code, "email")
            return await self.store.session(identity, email, mode)
        except APIError as error:
            if error.status == 503:
                LOGGER.info('{"event":"beta_verification_unavailable"}')
            await asyncio.sleep(max(0, AUTH_FAILURE_DELAY - (time.monotonic() - started)))
            raise APIError(401, INVALID) from error

    async def dispatch(self, request, account, digest, route):
        from .data import account_export  # The archive module is only needed on export.
        method = request.method
        if route == "session" and method in {"GET", "HEAD"}:
            return JSONResponse({"enabled": True, "account": account})
        if route == "logout" and method == "POST":
            await self.store.logout(digest)
            return self.clear_cookie(JSONResponse({"ok": True}))
        if route in {"code", "verify"} and method == "POST":
            if not await self.storage_ready():
                raise APIError(503, "The beta account service is not ready.")
            body = await request_json(request, 1024)
            if not isinstance(body, dict):
                raise APIError(400, "Enter your email and code.")
            email = email_address(body.get("email"))
            peer = request.client.host if request.client else "local"
            await self.store.prune()
            await self.store.throttle("peer:" + peer, "auth_" + route, 30 if route == "code" else 80, 600)
            await self.store.throttle("email:" + email, "auth_" + route, 3 if route == "code" else 8, 600)
            await self.store.throttle("beta-auth", "auth_" + route, 60 if route == "code" else 250, 600)
            if route == "code":
                return JSONResponse({"ok": True}, background=BackgroundTask(self.deliver_code, email))
            token = await self.verify_address(email, body.get("code"))
            await self.store.logout(digest)
            response = JSONResponse({"ok": True})
            response.set_cookie(COOKIE, token, max_age=self.store.lifetime, secure=True, httponly=True,
                                samesite="strict", path="/")
            return response
        if not account:
            raise APIError(401, "Sign in with the email address on your beta invitation.", "BETA_SIGN_IN")
        identity = account["id"]
        if route == "usage" and method == "GET":
            return JSONResponse(await self.store.usage(identity))
        if route == "account/export" and method == "GET":
            await self.store.throttle("export:" + identity, "auth_export", 3, 3600)
            return await account_export(request, self, account)
        if route == "account" and method == "DELETE":
            body = await request_json(request, 1024)
            if not isinstance(body, dict) or body.get("confirm") != account["email"]:
                raise APIError(400, "Confirm deletion with your account email address.")
            await self.store.status(identity, identity, "deletion_requested", self_service=True)
            return self.clear_cookie(JSONResponse({"status": "deletion_requested"}, 202))
        if route.startswith("admin/"):
            if account["role"] != "admin":
                raise APIError(403, "A beta administrator is required.")
            if route == "admin/status" and method == "GET":
                usage, roster, health = await asyncio.gather(self.store.usage(), self.store.roster(),
                                                            self.health(request.app.state.science))
                return JSONResponse({**roster, "usage": usage, "health": health})
            if route == "admin/invitations" and method in {"POST", "DELETE"}:
                body = await request_json(request, 1024)
                email = email_address(body.get("email") if isinstance(body, dict) else None)
                await self.store.throttle("admin:" + identity, "auth_invites", 16, 3600)
                await self.store.invite(identity, email, "send" if method == "POST" else "revoke")
                if method == "POST":
                    await self.auth.invite(email)
                    await self.store.sent(email)
                return JSONResponse({"ok": True})
            if route == "admin/limits" and method == "PUT":
                body = await request_json(request, 4096)
                return JSONResponse(await self.store.set_limits(identity, body if isinstance(body, dict) else {}))
            if route == "admin/accounts" and method == "PATCH":
                body = await request_json(request, 1024)
                target, status = (body.get(key) for key in ("id", "status")) if isinstance(body, dict) else ("", "")
                if not isinstance(target, str) or not IDENTITY.fullmatch(target) or status not in {"active", "disabled"}:
                    raise APIError(400, "Choose a beta account and a supported status.")
                await self.store.status(identity, target, status)
                return JSONResponse({"ok": True})
        raise APIError(404, "Beta endpoint not found.")


class BetaBoundary:
    def __init__(self, app, enabled):
        self.app, self.enabled = app, enabled

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"].lower().rstrip("/")
        if not self.enabled or not (path == "/api" or path.startswith("/api/")):
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        beta = request.app.state.beta
        try:
            if request.method in WRITE and request.headers.getlist("origin") != [beta.settings.app_origin]:
                raise APIError(403, "Submit changes from the signed-in beta site.")
            if request.headers.get("sec-fetch-site") not in {None, "none", "same-origin"}:
                raise APIError(403, "This request must come from the beta application.")
            raw_cookie = request.cookies.get(COOKIE, "")
            digest = sha256(raw_cookie) if TOKEN.fullmatch(raw_cookie) else ""
            account = await beta.store.authenticate(digest, touch=path != "/api/beta/session") if digest else None
            if path.startswith("/api/beta/"):
                response = await beta.dispatch(request, account, digest, path.removeprefix("/api/beta/"))
                return await response(scope, receive, send)
            if not account:
                raise APIError(401, "Sign in to open your private beta workspace.", "BETA_SIGN_IN")
            if not await beta.storage_ready():
                raise APIError(503, "The private beta data service is not ready.")
            if any(path == blocked or path.startswith(blocked + "/") for blocked in DISABLED):
                raise APIError(403, "This connection is outside the approved beta integrations.")
            supplied = request.headers.getlist("x-scrapetx-practice")
            if len(supplied) > 1 or supplied and not IDENTITY.fullmatch(supplied[0]):
                raise APIError(400, "Invalid practice workspace.")
            token, owner = await beta.store.scope(account["id"], supplied[0] if supplied else "")
            if request.method in WRITE:
                if beta.writes.locked():
                    raise APIError(429, "The beta is busy writing data. Retry shortly.")
                async with beta.writes:
                    await self.forward(beta, request, account, path, token, owner, send)
            else:
                await self.forward(beta, request, account, path, token, owner, send)
        except APIError as error:
            return await error.response()(scope, receive, send)

    async def forward(self, beta, request, account, path, token, owner, send):
        raw = await beta.admit_request(account["id"], path, request)
        scope = {**request.scope, "headers": [
            (name, value) for name, value in request.scope["headers"]
            if name not in {WORKSPACE_HEADER, SCOPE_HEADER, OWNER_HEADER, b"cookie", b"authorization"}
        ] + [(WORKSPACE_HEADER, token.encode())]}
        mark = OWNER.set(owner)
        try:
            async def replay():
                nonlocal raw
                if raw is not None:
                    data, raw = raw, None
                    return {"type": "http.request", "body": data, "more_body": False}
                return await request.receive()
            return await self.app(scope, replay, send)
        finally:
            OWNER.reset(mark)
