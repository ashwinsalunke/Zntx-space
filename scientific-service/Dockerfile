FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS python-source

FROM python-source AS dependencies
WORKDIR /build
COPY requirements.txt requirements-full.txt requirements-statistics.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --no-cache-dir -r requirements-full.txt \
    && /opt/venv/bin/python -m pip uninstall --yes pip

FROM python-source
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.13/ensurepip
COPY --from=dependencies /opt/venv /opt/venv
COPY scrapetx_science ./scrapetx_science
USER 10001:10001
EXPOSE 8787
CMD ["python", "-m", "uvicorn", "scrapetx_science.app:app", "--host", "0.0.0.0", "--port", "8787", "--workers", "1", "--limit-concurrency", "8", "--no-access-log"]
