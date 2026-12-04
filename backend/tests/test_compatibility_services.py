import asyncio
import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.connections import ConnectorVault
from backend.app.core import utc_now
from backend.app.docking import Docking
from backend.app.main import create_app

OWNER = "a" * 64
OTHER = "b" * 64
AUTH = {"X-Workspace-Token": OWNER}
SERP_KEY = "synthetic-serpapi-key-for-tests"


class ConnectorCompatibility(unittest.IsolatedAsyncioTestCase):
    async def test_first_use_of_a_shared_vault_publishes_one_complete_key(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = ConnectorVault(Path(directory))
            script = """
import { createConnectorVault } from './server/connector-vault.js';
const [directory, owner] = process.argv.slice(1);
const vault = createConnectorVault({ directory });
try { vault.set(owner, 'zotero', { apiKey: 'fixture-from-node' }); }
finally { vault.close(); }
"""
            await asyncio.gather(
                asyncio.to_thread(subprocess.run, ["node", "--input-type=module", "-e", script, directory, OWNER],
                                  cwd=ROOT, check=True, capture_output=True),
                vault.apply(OWNER, "serpapi", "put", {"apiKey": SERP_KEY}),
            )
            self.assertEqual((await vault.apply(OWNER, "zotero", "get"))["apiKey"], "fixture-from-node")
            self.assertEqual((await vault.apply(OWNER, "serpapi", "get"))["apiKey"], SERP_KEY)
            self.assertEqual((Path(directory) / "connector-vault.key").stat().st_size, 32)

    async def test_reads_existing_node_vault_and_rollback_reads_python_write(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder)
            script = """
import assert from 'node:assert/strict';
import { createConnectorVault } from './server/connector-vault.js';
const [directory, owner, other, operation] = process.argv.slice(1);
const storage = createConnectorVault({ directory });
try {
  if (operation === 'write') storage.set(owner, 'zotero', { apiKey: 'fixture-node-value' });
  else {
    assert.equal(storage.get(owner, 'serpapi').apiKey, 'fixture-python-value');
    assert.equal(storage.get(other, 'serpapi'), null);
  }
} finally { storage.close(); }
"""
            command = ["node", "--input-type=module", "-e", script, folder, OWNER, OTHER]
            subprocess.run([*command, "write"], cwd=ROOT, check=True, capture_output=True)
            vault = ConnectorVault(fixture)
            self.assertEqual(await vault.apply(OWNER, "zotero", "get"), {"apiKey": "fixture-node-value"})
            await vault.apply(OWNER, "serpapi", "put", {"apiKey": "fixture-python-value"})
            subprocess.run([*command, "read"], cwd=ROOT, check=True, capture_output=True)
            self.assertNotIn(b"fixture-python-value", (fixture / "connector-vault.db").read_bytes())
            self.assertEqual((fixture / "connector-vault.key").stat().st_mode & 0o777, 0o600)


class ExternalSearchCompatibility(unittest.TestCase):
    def test_private_connection_provider_filters_cache_and_provenance(self):
        calls = []

        def fake(request):
            self.assertEqual(request.url.host, "serpapi.com")
            if request.url.path == "/account.json":
                key = request.url.params["api_key"]
                return httpx.Response(200, json={"account_id": "fixture"}) if key == SERP_KEY else httpx.Response(401)
            calls.append(request.url.params)
            self.assertEqual(request.url.params["api_key"], SERP_KEY)
            engine = request.url.params["engine"]
            if engine == "google":
                return httpx.Response(200, json={"organic_results": [
                    {"title": "Optical measurement guide", "link": "https://example.com/measurement", "date": "May 2024"}
                ]})
            if engine == "google_patents":
                return httpx.Response(200, json={"organic_results": [
                    {"title": "Optical calibration apparatus", "patent_link": "https://patents.google.com/patent/US123456",
                     "publication_number": "US123456", "publication_date": "2024-05-10", "inventor": "A. Inventor"},
                    {"title": "Article", "is_scholar": True, "patent_link": "https://example.com/article"}
                ]})
            self.assertEqual(engine, "google_scholar")
            return httpx.Response(200, json={"search_metadata": {"status": "Success"}, "organic_results": [
                {"title": f"Calibration {SERP_KEY}", "link": "https://doi.org/10.1234%2Ffixture", "snippet": "A quoted search snippet.",
                 "publication_info": {"summary": "Author, 2024", "authors": [{"name": "A. Author"}]},
                 "inline_links": {"cited_by": {"total": 17}}, "resources": [{"file_format": "PDF", "link": "https://example.com/fixture.pdf"}]},
                {"title": "Provider archive", "link": "https://serpapi.com/search.json"},
            ]})

        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load({}, Path(directory))
            with TestClient(create_app(settings, service_transport=httpx.MockTransport(fake))) as client:
                status = "/api/connections/status"
                link = "/api/connections/serpapi"
                search = "/api/google-search/search?source=scholar&q=optical+calibration&yearFrom=2020&yearTo=2025"
                self.assertEqual(client.get(status).status_code, 401)
                self.assertEqual(client.get(search, headers=AUTH).json()["code"], "CONNECTION_REQUIRED")
                self.assertEqual(client.get(search + "&source=google", headers=AUTH).status_code, 400)
                self.assertEqual(client.post(link, headers=AUTH, json={"apiKey": SERP_KEY}).status_code, 200)
                self.assertEqual(client.post(link, headers=AUTH, json={"apiKey": "wrong-but-valid-format-fixture"}).status_code, 401)
                self.assertNotIn(SERP_KEY, client.get(status, headers=AUTH).text)
                result = client.get(search, headers=AUTH)
                self.assertEqual(result.status_code, 200)
                self.assertNotIn(SERP_KEY, result.text)
                item = result.json()["results"][0]
                self.assertEqual(len(result.json()["results"]), 1)
                self.assertEqual((item["doi"], item["abstract"], item["year"], item["citations"]), ("10.1234/fixture", "", 2024, 17))
                self.assertEqual(item["pdf"], "https://example.com/fixture.pdf")
                self.assertTrue(client.get(search, headers=AUTH).json()["cached"])
                self.assertEqual(len(calls), 1)
                self.assertEqual((calls[0]["as_ylo"], calls[0]["as_yhi"]), ("2020", "2025"))
                google = client.get("/api/google-search/search?source=google&q=optical+calibration", headers=AUTH).json()
                self.assertEqual((google["sourceId"], google["results"][0]["type"]), ("google", "webpage"))
                unsupported = client.get("/api/google-search/search?source=google&q=optical+calibration&yearFrom=2020", headers=AUTH)
                self.assertEqual(unsupported.json()["code"], "UNSUPPORTED_FILTER")
                patents = client.get("/api/google-search/search?source=patents&q=optical+calibration&yearFrom=2020", headers=AUTH).json()
                self.assertEqual([item["publicationNumber"] for item in patents["results"]], ["US123456"])
                self.assertEqual((calls[2]["engine"], calls[2]["after"]), ("google_patents", "publication:20200101"))
                self.assertEqual(client.get(search, headers={"X-Workspace-Token": OTHER}).json()["code"], "CONNECTION_REQUIRED")
                self.assertTrue(client.delete(link, headers=AUTH).json()["disconnected"])
                self.assertEqual(client.get(search, headers=AUTH).json()["code"], "CONNECTION_REQUIRED")


class DockingLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_native_queue_claims_only_staged_inputs_and_stops_active_job(self):
        engine_started = asyncio.Event()
        engine_cancelled = asyncio.Event()

        async def mocked_engine(request):
            self.assertEqual(request.url.path, "/_private/docking/execute")
            self.assertEqual(request.headers["x-scrapetx-internal"], "k" * 48)
            engine_started.set()
            try:
                await asyncio.Future()
            finally:
                engine_cancelled.set()

        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load({"SCRAPETX_LEGACY_URL": "http://127.0.0.1:5181", "SCRAPETX_INTERNAL_TOKEN": "k" * 48}, Path(directory))
            async with httpx.AsyncClient(transport=httpx.MockTransport(mocked_engine)) as remote:
                runner = Docking(settings, remote)
                runner.root.mkdir(parents=True)
                with closing(sqlite3.connect(runner.db)) as db, db:
                    db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY,scope TEXT,created_at TEXT,status TEXT,manifest TEXT)")
                await runner.start()
                job = {"id": str(uuid4()), "status": "queued", "createdAt": utc_now(), "parameters": {"numModes": 1}}
                location = runner.root / "runs" / job["id"]
                location.mkdir(parents=True)
                try:
                    with closing(sqlite3.connect(runner.db)) as db, db:
                        db.execute("INSERT INTO jobs VALUES(?,?,?,?,?)", (job["id"], OWNER, job["createdAt"], "queued", json.dumps(job)))
                    await asyncio.sleep(.55)
                    self.assertFalse(engine_started.is_set())
                    (location / ".ready").touch()
                    await asyncio.wait_for(engine_started.wait(), 3)
                    self.assertEqual(runner.active, (OWNER, job["id"]))
                    latest = (await runner.read("SELECT scope,manifest FROM jobs WHERE id=?", (job["id"],)))[0][1]
                    self.assertEqual(latest["status"], "running")
                    await runner.save(OWNER, {**job, "status": "cancelled"}, "running")
                    runner.task.cancel()
                    await asyncio.wait_for(engine_cancelled.wait(), 3)
                    saved = (await runner.read("SELECT scope,manifest FROM jobs WHERE id=?", (job["id"],)))[0][1]
                    self.assertEqual(saved["status"], "cancelled")
                    self.assertFalse(await runner.save(OWNER, {**job, "status": "completed"}, "running"))
                finally:
                    await runner.close()
