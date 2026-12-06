import uvicorn

from .config import Settings


if __name__ == "__main__":
    settings = Settings.load().values
    uvicorn.run(
        "backend.app.main:app",
        host=settings.get("HOST", "127.0.0.1"),
        port=int(settings.get("PORT", "5180")),
        # The application lifespan owns the persistent scientific and docking queues.
        workers=1,
        access_log=False,
        limit_concurrency=48 if settings.get("SCRAPETX_BETA_ENABLED") == "1" else None,
        proxy_headers=settings.get("TRUST_PROXY") == "1",
        forwarded_allow_ips=settings.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
    )
