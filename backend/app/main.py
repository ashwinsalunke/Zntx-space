from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
import httpx
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse

from .compatibility import CompatibilityAPI, RejectCookies
from .ai import AIProvider, private_credential, provider_api
from .beta.gate import Beta, BetaBoundary, OWNER, beta_enabled, validate_beta
from .beta.data import volume_lock
from .config import Settings
from .connections import Connections
from .core import APIError, PublicBoundary, TOKEN, configure_logging
from .docking import Docking
from .evidence import evidence_api
from .europe_pmc import EuropePMC, europe_api
from .intelligence import planning_api
from .public_ai import PublicAI
from .knowledge_graph.api import GraphAPI
from .lab.api import LabAPI
from .ranking import HybridRanker, rank_api
from .research.api import ResearchAPI
from .science_api import ScienceAPI
from .search_connector import ExternalSearch
from .statistics_api import StatisticsAPI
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
    validate_beta(settings)
    gated = beta_enabled(settings)
    configure_logging()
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
            AsyncExitStack() as cleanup,
        ):
            private.cookies.jar.set_policy(RejectCookies())
            services.cookies.jar.set_policy(RejectCookies())
            app.state.compatibility = CompatibilityAPI(settings.legacy_origin, settings.token, private)
            beta = Beta(settings, services) if gated else None
            app.state.beta = beta
            if beta:
                cleanup.enter_context(volume_lock(beta.root))
                services.event_hooks["request"].append(beta.on_external)
                services.event_hooks["response"].append(beta.on_external_response)
                await beta.start()
            workspace_key = beta.auth.secret if beta else publishable
            app.state.workspaces = WorkspaceStore(settings.sqlite, PostgrestWorkspace(
                supabase, workspace_key, services, server_only=gated) if cloud else None)
            app.state.services = services
            app.state.ai = AIProvider(settings.values, services, beta=beta)
            app.state.public_ai = PublicAI(app.state.ai) if settings.values.get("SCRAPETX_PYTHON_AI", "1") == "1" else None
            app.state.connections = Connections(settings, services) if settings.values.get("SCRAPETX_PYTHON_CONNECTIONS", "1") == "1" else None
            search = ExternalSearch(app.state.connections) if app.state.connections else None
            app.state.external_search = search
            app.state.ranks = HybridRanker(settings, services, app.state.ai)
            app.state.europe = EuropePMC(services)
            docking = Docking(settings, private, beta=beta) if settings.values.get("SCRAPETX_PYTHON_DOCKING") == "1" else None
            app.state.docking = docking
            native_science = settings.values.get("SCRAPETX_PYTHON_SCIENCE") == "1"
            own_jobs = native_science or settings.values.get("SCRAPETX_PYTHON_MOLECULES") == "1"
            science = ScienceAPI(settings, services, private, app.state.ai, beta=beta) if own_jobs else None
            app.state.science = science if native_science else None
            app.state.statistics = StatisticsAPI(science) if native_science else None
            app.state.graph = GraphAPI(science.knowledge_graph) if native_science else None
            app.state.lab = LabAPI(science, app.state.statistics) if native_science else None
            research = (ResearchAPI(settings, services, science, app.state.statistics, app.state.lab, app.state.ranks, app.state.europe)
                        if native_science and settings.values.get("SCRAPETX_RESEARCH_SESSIONS", "1") == "1" else None)
            app.state.research = research
            if beta:
                beta.queues = (science.store, research.store) if research else (science.store,)
            if docking:
                await docking.start()
            if science and science.base:
                science.runner.start()
            if research:
                research.start()
            try:
                yield
            finally:
                if research:
                    await research.close()
                if science:
                    await science.runner.close()
                if docking:
                    await docking.close()
                if search:
                    await search.close()
                await app.state.workspaces.close()

    app = FastAPI(title="scrapeTx", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan, redirect_slashes=False)
    app.add_middleware(BetaBoundary, enabled=gated)
    app.add_middleware(PublicBoundary, settings=settings)

    @app.exception_handler(APIError)
    async def api_error(_request, exc):
        return exc.response()

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/readyz")
    async def readyz(request: Request):
        beta = request.app.state.beta
        science = request.app.state.science
        if beta:
            health = await beta.health(science)
            ready = all(health[key] for key in ("database", "scientific", "compatibility")) and health["freeBytes"] >= beta.disk_floor
        else:
            ready = not science or (await science.status())["ready"]
        return JSONResponse({"ok": bool(ready)}, 200 if ready else 503, headers={"Cache-Control": "no-store"})

    async def owned_operation(request, handler):
        if not gated:
            return await handler(request, settings.token)
        private_credential(request, settings.token)
        values = request.headers.getlist("x-scrapetx-workspace-hash")
        if len(values) != 1 or not TOKEN.fullmatch(values[0]):
            raise APIError(403, "Private beta owner context is required.")
        await request.app.state.beta.require_owner(values[0])
        mark = OWNER.set(values[0])
        try:
            return await handler(request, settings.token)
        finally:
            OWNER.reset(mark)

    @app.post("/internal/v1/ai")
    async def provider(request: Request):
        return await owned_operation(request, provider_api)

    @app.post("/internal/v1/evidence")
    async def evidence(request: Request):
        return await evidence_api(request, settings.token)

    @app.post("/internal/v1/rank")
    async def rank(request: Request):
        return await owned_operation(request, rank_api)

    @app.post("/internal/v1/europe-pmc")
    async def europe(request: Request):
        return await owned_operation(request, europe_api)

    @app.post("/internal/v1/beta/external")
    async def external(request: Request):
        async def charge(req, _key):
            await req.app.state.beta.external(OWNER.get())
            return JSONResponse({"admitted": True})
        if not gated:
            raise APIError(404, "API endpoint not found.")
        return await owned_operation(request, charge)

    @app.get("/internal/v1/beta/operations")
    async def operational_status(request: Request):
        if not gated:
            raise APIError(404, "API endpoint not found.")
        private_credential(request, settings.token)
        report = await request.app.state.beta.operational_status(request.app.state.science, request.app.state.docking)
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    @app.post("/internal/v1/scientific/submit")
    async def submit_scientific(request: Request):
        if not request.app.state.science:
            raise APIError(404, "API endpoint not found.")
        return await request.app.state.science.submit_prepared(request)

    @app.post("/internal/v1/scientific/usage")
    async def scientific_usage(request: Request):
        if not request.app.state.science:
            raise APIError(404, "API endpoint not found.")
        return await request.app.state.science.store_usage(request)

    @app.post("/api/scientific/intelligence/plan")
    async def plan(request: Request):
        return await planning_api(request)

    @app.api_route("/{route:path}", methods=METHODS, include_in_schema=False)
    async def dispatch(request: Request, route: str):
        lower = route.lower().removesuffix("/")
        if lower == "api" or lower.startswith("api/"):
            if request.method in {"GET", "HEAD"}:
                if lower == "api/beta/session":
                    return JSONResponse({"enabled": False, "account": None})
                if lower == "api/health":
                    return JSONResponse({"ok": True, "storage": storage_name, "cloud": cloud, "mode": "research", "providers": PROVIDERS})
                if lower == "api/config":
                    return JSONResponse({"storage": storage_name, "cloud": cloud, "projectUrl": None if gated else supabase or None,
                                         "workspaceMode": "private beta account" if gated else "private browser workspace", "version": "0.3.0"})
            result = await workspace_api(request, request.app.state.workspaces)
            if result is None and lower.startswith("api/ai/") and request.app.state.public_ai:
                result = await request.app.state.public_ai.dispatch(request, lower.split("/", 2)[-1])
            if result is None and lower.startswith("api/docking/") and request.app.state.docking:
                result = await request.app.state.docking.dispatch(request, route.removesuffix("/").split("/", 2)[-1])
            if result is None and lower.startswith("api/connections/") and request.app.state.connections:
                result = await request.app.state.connections.dispatch(request, lower.split("/", 2)[-1])
            if result is None and lower == "api/google-search/search" and request.method in {"GET", "HEAD"} and request.app.state.external_search:
                result = await request.app.state.external_search.dispatch(request)
            if result is None and lower.startswith("api/scientific/statistics/") and request.app.state.statistics:
                result = await request.app.state.statistics.dispatch(request, route.removesuffix("/").split("/", 3)[-1])
            if result is None and lower.startswith("api/scientific/knowledge-graph/") and request.app.state.graph:
                result = await request.app.state.graph.dispatch(request, route.removesuffix("/").split("/", 3)[-1])
            if result is None and lower.startswith("api/scientific/") and request.app.state.science:
                result = await request.app.state.science.dispatch(request, route.removesuffix("/").split("/", 2)[-1])
            if result is None and lower.startswith("api/lab/"):
                if not request.app.state.lab:
                    raise APIError(503, "Use the Python scientific backend to open the laboratory.")
                result = await request.app.state.lab.dispatch(request, route.removesuffix("/").split("/", 2)[-1])
            if result is None and lower.startswith("api/research-sessions/"):
                if not request.app.state.research:
                    raise APIError(503, "Research sessions are unavailable in this runtime.")
                result = await request.app.state.research.dispatch(request, route.removesuffix("/").split("/", 2)[-1])
            return result if result is not None else await request.app.state.compatibility.forward(request)
        if lower in {"internal", "_private"} or lower.startswith(("internal/", "_private/")):
            raise APIError(404, "API endpoint not found.")
        return static_response(settings, request)

    return app


app = create_app()
