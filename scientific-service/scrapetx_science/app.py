import asyncio
import hmac
import importlib.util
import json
import os
import re
import sys

from fastapi import FastAPI, HTTPException, Request
from starlette.requests import ClientDisconnect

from .limits import MAX_REQUEST_BYTES, PARSER_VERSION, STATISTICS_VERSION
from .recognizer import model_available


def create_app(token=None, *, processing_timeout=45, recognition_timeout=82):
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    secret = os.environ.get("SCIENTIFIC_SERVICE_TOKEN", "") if token is None else token
    workers = asyncio.Semaphore(2)
    vision_worker = asyncio.Semaphore(1)
    statistics_worker = asyncio.Semaphore(1)
    statistics_enabled = all(importlib.util.find_spec(name) is not None for name in ("numpy", "scipy", "pandas", "statsmodels"))
    recognition_python = os.environ.get("SCIENTIFIC_RECOGNITION_PYTHON", "")
    recognition_home = os.environ.get("SCIENTIFIC_RECOGNITION_HOME", "")

    def recognition_ready():
        return (os.path.isabs(recognition_python) and os.path.isfile(recognition_python)
                and os.access(recognition_python, os.X_OK) and model_available(recognition_home))

    def authorize(request):
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", secret):
            raise HTTPException(503, "The scientific service is missing its authentication configuration.")
        expected = ("Bearer " + secret).encode("ascii")
        supplied = request.headers.get("authorization", "").encode("latin1")
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(401, "Scientific service authentication required.")

    @app.get("/v1/health")
    async def health(request: Request):
        authorize(request)
        return {
            "version": PARSER_VERSION, "jats": True, "datasets": True,
            "pdf": importlib.util.find_spec("pdfplumber") is not None,
            "rdkit": importlib.util.find_spec("rdkit") is not None,
            "figureRegions": importlib.util.find_spec("pdfplumber") is not None,
            "chemicalRecognition": recognition_ready(),
            "statistics": STATISTICS_VERSION if statistics_enabled else None,
        }

    async def invoke(operation, request):
        authorize(request)
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
            raise HTTPException(415, "Use application/json.")
        recognition = operation == "recognize"
        pool = {"recognize": vision_worker, "statistics": statistics_worker}.get(operation, workers)
        if recognition and not recognition_ready():
            raise HTTPException(503, "Configure the optional CPU recognition worker and its approved model.")
        if operation == "statistics" and not statistics_enabled:
            raise HTTPException(503, "Install the statistics requirements in the private scientific service.")
        if pool.locked():
            raise HTTPException(429, "Scientific processing is busy. Retry shortly.")
        async with pool:
            body = bytearray()
            try:
                async with asyncio.timeout(10):
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > (1_440_000 if recognition else MAX_REQUEST_BYTES):
                            raise HTTPException(413, "Scientific request is too large.")
                        body.extend(chunk)
            except (TimeoutError, ClientDisconnect) as error:
                raise HTTPException(408, "Scientific request transfer did not finish.") from error

            env = {key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT"}}
            env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONIOENCODING": "utf-8"})
            runner = [sys.executable, "-m", "scrapetx_science.worker", operation]
            if recognition:
                runner = [recognition_python, "-m", "scrapetx_science.recognizer"]
                env.update({"PYSTOW_HOME": recognition_home, "CUDA_VISIBLE_DEVICES": "-1", "TF_CPP_MIN_LOG_LEVEL": "3",
                            "TF_NUM_INTRAOP_THREADS": "2", "TF_NUM_INTEROP_THREADS": "1"})
            child = await asyncio.create_subprocess_exec(
                *runner,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, env=env,
            )
            pending = asyncio.create_task(child.communicate(body))
            try:
                async with asyncio.timeout(recognition_timeout if recognition else processing_timeout):
                    while not pending.done():
                        await asyncio.wait([pending], timeout=0.22)
                        if not pending.done() and await request.is_disconnected():
                            raise HTTPException(499, "Scientific request was cancelled.")
            except TimeoutError as error:
                raise HTTPException(504, "Scientific processing exceeded its time limit.") from error
            finally:
                if child.returncode is None and not pending.done():
                    try:
                        child.kill()
                    except ProcessLookupError:
                        pass
                output, _ = await pending
            if child.returncode:
                raise HTTPException(422, "The parser could not finish within its resource limits.")
            try:
                data = json.loads(output)
                if "result" in data:
                    return data["result"]
                raise HTTPException(data["status"], data["error"])
            except (ValueError, KeyError) as error:
                raise HTTPException(502, "The parser returned an incomplete result.") from error

    @app.post("/v1/extract")
    async def extract(request: Request):
        return await invoke("extract", request)

    @app.post("/v1/molecule")
    async def molecule(request: Request):
        return await invoke("molecule", request)

    @app.post("/v1/compare-molecules")
    async def compare_molecules(request: Request):
        return await invoke("compare-molecules", request)

    @app.post("/v1/render-figure")
    async def render_figure(request: Request):
        return await invoke("render-figure", request)

    @app.post("/v1/recognize-figure")
    async def recognize_figure(request: Request):
        return await invoke("recognize", request)

    @app.post("/v1/statistics")
    async def statistics(request: Request):
        return await invoke("statistics", request)

    return app


app = create_app()
