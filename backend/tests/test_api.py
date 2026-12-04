import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.workspace import SQL_SCHEMA

OWNER = "a" * 64
OTHER = "b" * 64
INTERNAL = "p" * 48
AUTH = {"X-Workspace-Token": OWNER}
FOREIGN = {"X-Workspace-Token": OTHER}


class WorkspaceAPI(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.settings = Settings.load({"NODE_ENV": "production"}, self.root)
        self.client = self.enterContext(TestClient(create_app(self.settings)))

    def test_migrates_zero_rows_and_reads_existing_node_database(self):
        self.settings.sqlite.parent.mkdir()
        with closing(sqlite3.connect(self.settings.sqlite)) as connection, connection:
            connection.executescript(SQL_SCHEMA)
            data = {"title": "Existing notebook", "createdAt": "original", "document": {"type": "doc"}}
            connection.execute("INSERT INTO workspace_records VALUES(?,?,?,?,?,?)",
                               (hashlib.sha256(OWNER.encode()).hexdigest(), "notes", "shared/one",
                                json.dumps(data), "created", "modified"))
        path = "/api/records/notes/shared%2Fone"
        row = self.client.get(path, headers=AUTH).json()
        self.assertEqual(row, {**data, "id": "shared/one", "updatedAt": "modified"})
        self.assertEqual(self.client.get(path, headers=FOREIGN).status_code, 404)
        self.assertEqual(self.client.get("/api/records/notes/shared/one", headers=AUTH).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.put(path, headers=AUTH, json={"title": "Edited"}).status_code, 200)
        with closing(sqlite3.connect(self.settings.sqlite)) as connection:
            self.assertEqual(connection.execute("SELECT created_at,data FROM workspace_records").fetchone()[0], "created")

    def test_attachment_history_scope_and_projects(self):
        self.assertEqual(self.client.put("/api/records/projects/p", headers=AUTH,
                                         json={"type": "research-project", "title": "Research"}).status_code, 200)
        headers = {**AUTH, "X-Research-Project": "p"}
        self.assertEqual(self.client.put("/api/drafts/d", headers=headers, json={"title": "Draft", "content": "Text"}).status_code, 200)
        self.assertEqual(self.client.put("/api/records/drafts/d", headers=AUTH, json={"title": "Edited"}).status_code, 200)
        self.assertEqual(self.client.get("/api/drafts", headers=AUTH).json()[0]["projectIds"], ["p"])
        denied = self.client.put("/api/records/notes/n", headers={**FOREIGN, "X-Research-Project": "p"}, json={"title": "Note"})
        self.assertEqual(denied.status_code, 400)
        for token in (AUTH, FOREIGN):
            for item in ("one", "two"):
                self.assertEqual(self.client.put("/api/records/searches/" + item, headers=token,
                                                 json={"query": "Same, (query)"}).status_code, 200)
        self.assertEqual(self.client.delete("/api/history/one", headers=AUTH).status_code, 200)
        self.assertEqual(self.client.get("/api/history", headers=AUTH).json(), [])
        self.assertEqual(len(self.client.get("/api/history", headers=FOREIGN).json()), 2)
        self.assertEqual(self.client.delete("/api/history", headers=FOREIGN).status_code, 200)
        self.assertEqual(self.client.get("/api/history", headers=FOREIGN).json(), [])

    def test_library_records_and_explicit_project_attachment_share_existing_storage(self):
        self.assertEqual(self.client.put("/api/records/projects/p", headers=AUTH,
            json={"type": "research-project", "title": "Fixture project"}).status_code, 200)
        saved = self.client.post("/api/library", headers=AUTH, json={"id": "sample", "title": "Calibrated optics"})
        self.assertEqual(saved.status_code, 201)
        attached = self.client.post("/api/project-items/papers/sample", headers=AUTH, json={"projectId": "p"})
        self.assertEqual(attached.status_code, 200)
        self.assertTrue(attached.json()["ok"])
        library = self.client.get("/api/library", headers=AUTH).json()
        self.assertEqual(library[0]["savedAt"], saved.json()["updatedAt"])
        self.assertEqual(self.client.get("/api/records/papers", headers=AUTH).json()[0]["projectIds"], ["p"])
        self.assertEqual(self.client.get("/api/library", headers=FOREIGN).json(), [])
        self.assertEqual(self.client.delete("/api/library/sample", headers=AUTH).status_code, 200)
        self.assertEqual(self.client.get("/api/records/papers/sample", headers=AUTH).status_code, 404)
        self.assertEqual(self.client.delete("/api/records/projects/p", headers=AUTH).status_code, 200)

    def test_origins_redacted_config_and_unknown_api(self):
        self.assertEqual(self.client.get("/api/health", headers={"Origin": "https://foreign.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/health", headers={"Origin": "http://testserver"}).status_code, 200)
        self.assertEqual(self.client.get("/api/missing").json(), {"error": "API endpoint not found."})
        self.assertEqual(self.client.get("/internal/v1/provider").status_code, 404)
        self.assertEqual(self.client.get("/api/health").headers["cache-control"], "no-store")

    def test_static_assets_stay_inside_dist(self):
        dist = self.root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text('<div id="root"></div>')
        (dist / "assets" / "a.js").write_text("export default 1")
        (self.root / "private.txt").write_text("never returned")
        (dist / "assets" / "outside.txt").symlink_to(self.root / "private.txt")
        self.assertIn('id="root"', self.client.get("/scientific-report").text)
        self.assertEqual(self.client.get("/assets/a.js").status_code, 200)
        self.assertEqual(self.client.get("/assets/outside.txt").status_code, 404)
        self.assertEqual(self.client.get("/assets/absent.js").status_code, 404)


class CompatibilityAPI(unittest.TestCase):
    def test_streaming_cookies_headers_binary_encoding_and_redirect(self):
        seen = []

        def old_api(request):
            seen.append(request)
            if request.url.path.endswith("callback"):
                return httpx.Response(303, headers=[("Location", "/library?linked=1"),
                    ("Set-Cookie", "flow=one; Path=/"), ("Set-Cookie", "more=two; Path=/")])
            return httpx.Response(200, content=b"%PDF-1.7", headers={
                "content-type": "application/pdf", "content-disposition": 'attachment; filename="paper.pdf"'})

        settings = Settings.load({"SCRAPETX_LEGACY_URL": "http://127.0.0.1:5181", "SCRAPETX_INTERNAL_TOKEN": INTERNAL})
        with TestClient(create_app(settings, compatibility_transport=httpx.MockTransport(old_api))) as client:
            redirect = client.get("/api/library-sync/mendeley/callback", follow_redirects=False)
            self.assertEqual((redirect.status_code, redirect.headers["location"]), (303, "/library?linked=1"))
            self.assertEqual(len(redirect.headers.get_list("set-cookie")), 2)
            client.cookies.clear()
            document = client.get("/api/source-pdf?key=%2Fencoded", headers={**AUTH, "X-Scrapetx-Internal": "forged",
                                                                           "X-Forwarded-For": "192.0.2.4"})
            self.assertEqual(document.content, b"%PDF-1.7")
            self.assertEqual(seen[1].headers["x-scrapetx-internal"], INTERNAL)
            self.assertEqual(seen[1].headers["x-workspace-token"], OWNER)
            self.assertNotIn("cookie", seen[1].headers)
            self.assertNotIn("x-forwarded-for", seen[1].headers)
            self.assertEqual(seen[1].url.raw_path, b"/api/source-pdf?key=%2Fencoded")

    def test_cloud_keeps_capability_header_and_maps_provider_errors(self):
        def cloud(request):
            self.assertEqual(request.headers["x-workspace-token"], OWNER)
            self.assertEqual(request.headers["apikey"], "synthetic-key")
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(request.url.path, "/rest/v1/zntx_records")
            return httpx.Response(403, json={"message": "private provider detail"})

        settings = Settings.load({"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "synthetic-key"})
        with TestClient(create_app(settings, service_transport=httpx.MockTransport(cloud))) as client:
            response = client.get("/api/records/notes", headers=AUTH)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "CLOUD_ACCESS_DENIED")
        self.assertNotIn("private provider detail", response.text)
