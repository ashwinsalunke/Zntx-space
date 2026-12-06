FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt requirements-full.txt requirements-statistics.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade zlib1g libzstd1 libpam0g libpam-modules libpam-modules-bin libpam-runtime \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir -r requirements-full.txt \
    && python -m pip uninstall --yes pip
COPY scrapetx_science ./scrapetx_science
USER 10001:10001
EXPOSE 8787
CMD ["python", "-m", "uvicorn", "scrapetx_science.app:app", "--host", "0.0.0.0", "--port", "8787", "--workers", "1", "--limit-concurrency", "8", "--no-access-log"]
