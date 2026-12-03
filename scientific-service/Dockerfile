FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt requirements-full.txt ./
RUN pip install --no-cache-dir -r requirements-full.txt
COPY scrapetx_science ./scrapetx_science
USER 10001:10001
EXPOSE 8787
CMD ["python", "-m", "uvicorn", "scrapetx_science.app:app", "--host", "0.0.0.0", "--port", "8787", "--limit-concurrency", "8", "--no-access-log"]
