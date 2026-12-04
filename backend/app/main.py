from contextlib import asynccontextmanager
import logging
import sqlite3

from fastapi import FastAPI, Request
import httpx
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse

from .compatibility import CompatibilityAPI, RejectCookies
from .ai import AIProvider, provider_api
from .config import Settings
from .core import APIError, PublicBoundary
from .europe_pmc import EuropePMC, europe_api
from .intelligence import planning_api
from .jobs import MoleculeWorker
from .ranking import HybridRanker, rank_api
from .workspace import PostgrestWorkspace, WorkspaceStore, workspace_api

PROVIDERS = ["Crossref", "Europe PMC", "PubMed", "PubChem", "ChEMBL", "ClinicalTrials.gov", "openFDA"]
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def static_response(settings, request):
    if request.method not in {"GET", "HEAD"} or not settings.production:
        return PlainTextResponse("Not found.", 404)
    root = settings.dist.resolve()
    relative = request.url.path.lstrip("/")
    target = (root / relative).resolve()
    if target.is_relative_to(root) and target.is_file() and not any(part.startswith(".") for part in target.relative_to(root).parts):
        headers = {"Cache-Control": "public, max-age=31536000, immutable"} if relative.startswith("assets/") else {}
        return FileResponse(target, headers=headers)
    if relative.startswith("assets/"):
        return PlainTextResponse("Asset not found.", 404)
    if (root / "index.html").is_file():
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
    return PlainTextResponse("Build the frontend before starting the production server.", 503)


def create_app(settings=None, *, compatibility_transport=None, service_transport=None):
    settings = settings or Settings.load()
    settings.validate()
    supabase, publishable = settings.supabase
    cloud = bool(supabase and publishable)
    storage_name = "Supabase" if cloud else "Local SQLite"

    @asynccontextmanager
    async def lifespan(app):
        async with (
            httpx.AsyncClient(transport=compatibility_transport, trust_env=False, timeout=httpx.Timeout(185, connect=3, pool=3),
                              limits=httpx.Limits(max_connections=40, max_keepalive_connections=20)) as private,
            httpx.AsyncClient(transport=service_transport, trust_env=False, timeout=httpx.Timeout(15, connect=4, pool=3),
                              limits=httpx.Limits(max_connections=30, max_keepalive_connections=15)) as services,
        ):
            private.cookies.jar.set_policy(RejectCookies())
            services.cookies.jar.set_policy(RejectCookies())
            app.state.compatibility = CompatibilityAPI(settings.legacy_origin, settings.token, private)
            app.state.workspaces = WorkspaceStore(settings.sqlite, PostgrestWorkspace(supabase, publishable, services) if cloud else None)
            app.state.services = services
            app.state.ai = AIProvider(settings.values, services)
            app.state.ranks = HybridRanker(settings, services, app.state.ai)
            app.state.europe = EuropePMC(services)
            worker = MoleculeWorker(settings, services, private) if settings.values.get("SCRAPETX_PYTHON_MOLECULES") == "1" else None
            if worker:
                worker.start()
            try:
                yield
            finally:
                if worker:
                    await worker.close()

    app = FastAPI(title="scrapeTx", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan, redirect_slashes=False)
    app.add_middleware(PublicBoundary, settings=settings)

    @app.exception_handler(APIError)
    async def api_error(_request, exc):
        return exc.response()

    @app.exception_handler(Exception)
    async def internal_error(_request, exc):
        logging.getLogger("scrapetx.api").error("request_failed %s", type(exc).__name__)
        if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower():
            return APIError(503, "Workspace storage is busy. Please retry.").response()
        return APIError(500, "Unable to complete this request. Please retry.").response()

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.post("/internal/v1/ai")
    async def provider(request: Request):
        return await provider_api(request, settings.token)

    @app.post("/internal/v1/rank")
    async def rank(request: Request):
        return await rank_api(request, settings.token)

    @app.post("/internal/v1/europe-pmc")
    async def europe(request: Request):
        return await europe_api(request, settings.token)

    @app.post("/api/scientific/intelligence/plan")
    async def plan(request: Request):
        return await planning_api(request)

    @app.api_route("/{route:path}", methods=METHODS, include_in_schema=False)
    async def dispatch(request: Request, route: str):
        lower = route.lower().removesuffix("/")
        if lower == "api" or lower.startswith("api/"):
            if request.method in {"GET", "HEAD"}:
                if lower == "api/health":
                    return JSONResponse({"ok": True, "storage": storage_name, "cloud": cloud, "mode": "research", "providers": PROVIDERS})
                if lower == "api/config":
                    return JSONResponse({"storage": storage_name, "cloud": cloud, "projectUrl": supabase or None,
                                         "workspaceMode": "private browser workspace", "version": "0.3.0"})
            result = await workspace_api(request, request.app.state.workspaces)
            return result if result is not None else await request.app.state.compatibility.forward(request)
        if lower == "internal" or lower.startswith("internal/"):
            raise APIError(404, "API endpoint not found.")
        return static_response(settings, request)

    return app


app = create_app()
