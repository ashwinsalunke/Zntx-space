import asyncio
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.core import sha256
from backend.app.jobs import new_job
from backend.app.main import create_app
from backend.app.science_storage import ScientificJobs
from backend.app.statistics_exports import safe_cell

TOKEN = "a" * 64
OWNER = sha256(TOKEN)
HEADERS = {"X-Workspace-Token": TOKEN, "X-Research-Project": "project"}
AUTH = "s" * 32
SOURCE = b'group,value\n"a\nA",1\nb,3\n'
DATASET = {"source": "upload", "name": "study.csv", "data": base64.b64encode(SOURCE).decode(), "authorized": True}


async def seed(settings):
    store = ScientificJobs(settings, None)
    document = await store.create(new_job(OWNER, "project", "document", "Optical reference", {}, []))
    measured = {"id": "m1", "metric": "Transmission", "value": 61, "dataKind": "measured", "unit": "%",
                "verificationStatus": "human-verified", "comparator": "=",
                "evidence": {"location": {"fileName": "calibration.csv", "line": 2}, "quote": "61 %"}}
    await store.patch(document, {"status": "completed", "result": {"measurements": [
        measured, {**measured, "id": "m2", "value": 73, "verificationStatus": "rejected"},
        {**measured, "id": "m3", "value": 68, "dataKind": "predicted"},
    ]}})
    reports = []
    for index in range(2):
        row = await store.create(new_job(OWNER, "project", "report", "Optical report", {}, [index]))
        await store.patch(row, {"status": "completed", "result": {"documentIds": [document["id"]]}})
        reports.append("/api/scientific/statistics/" + row["id"])
    return *reports, document["id"]


class StatisticsHTTP(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = Settings.load({
            "SCRAPETX_PYTHON_SCIENCE": "1", "SCIENTIFIC_SERVICE_TOKEN": AUTH, "SCIENTIFIC_SERVICE_URL": "http://127.0.0.1:9191",
            "AI_PROVIDER": "google", "AI_MODEL": "test-fixture", "AI_API_KEY": "unit-fixture-key",
        }, Path(temporary))
        self.root, self.other, self.document = asyncio.run(seed(self.settings))
        self.calls = []
        self.ai_calls = []
        self.ai_answer = {"selected": ["choice-1"]}
        self.wait_for_cancellation = False
        self.bad_chart_row = False

        async def processor(request):
            if request.url.host == "generativelanguage.googleapis.com":
                self.ai_calls.append(json.loads(request.content))
                return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [
                    {"text": json.dumps(self.ai_answer)},
                ]}}]})
            self.assertEqual(request.headers["Authorization"], "Bearer " + AUTH)
            if request.url.path == "/v1/health":
                return httpx.Response(200, json={"statistics": "1.0.0"})
            self.assertEqual(request.url.path, "/v1/statistics")
            body = json.loads(request.content)
            self.calls.append(body)
            if self.wait_for_cancellation:
                self.processor_started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    self.processor_cancelled.set()
            return httpx.Response(200, json={
                "engineVersion": "1.0.0", "libraries": {"numpy": "fixture"}, "spec": body["spec"],
                "label": "Descriptive statistics", "metrics": [{"id": "g1-mean", "label": "=Fixture", "value": 2.0,
                                                              "unit": "", "rows": [0, 1]}],
                "preprocessing": {"usedRows": [0, 1], "missingRows": []},
                "chart": {"type": "scatter", "points": [{"x": 0, "y": 1, "row": 0},
                                                       {"x": 0, "y": 3, "row": 20 if self.bad_chart_row else 1}]},
                "details": {}, "warnings": [],
            })

        self.application = create_app(self.settings, service_transport=httpx.MockTransport(processor))
        self.client = self.enterContext(TestClient(self.application))
        self.client.put("/api/records/projects/project", headers=HEADERS, json={"type": "research-project", "title": "Fixture"})

    def upload(self):
        response = self.client.post(self.root + "/datasets", headers=HEADERS, json=DATASET)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_dataset_versions_preserve_original_rows_and_report_scope(self):
        self.assertEqual(self.client.get(self.root).status_code, 401)
        response = self.client.post(self.root + "/datasets", headers=HEADERS, json={**DATASET, "authorized": False})
        self.assertEqual(response.status_code, 403)
        entry = self.upload()
        self.assertEqual(entry["source"]["sha256"], sha256(SOURCE))
        self.assertEqual(entry["rowCount"], 2)
        same = self.client.post(self.root + "/datasets", headers=HEADERS, json=DATASET)
        self.assertEqual((same.status_code, same.json()["id"], same.json()["reused"]), (200, entry["id"], True))
        relative = "/datasets/" + entry["id"]
        source = self.client.get(self.root + relative + "/rows/1", headers=HEADERS).json()
        self.assertEqual(source["locator"]["line"], 4)
        self.assertEqual(source["cells"]["value"], "3")
        self.assertEqual(self.client.get(self.other + relative, headers=HEADERS).status_code, 404)
        self.assertEqual(self.client.get(self.root, headers={**HEADERS, "X-Workspace-Token": "f" * 64}).status_code, 404)
        self.assertEqual(self.client.get(self.root, headers={**HEADERS, "X-Research-Project": "wrong"}).status_code, 404)

    def test_document_import_uses_only_verified_measured_values(self):
        data = {"source": "document", "documentId": self.document}
        response = self.client.post(self.root + "/datasets", headers=HEADERS, json=data)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["rowCount"], 1)
        row = self.client.get(self.root + "/datasets/" + response.json()["id"] + "/rows/0", headers=HEADERS).json()
        self.assertEqual(row["locator"]["documentId"], self.document)
        self.assertEqual(row["locator"]["measurementId"], "m1")
        self.assertEqual(row["cells"]["value"], "61")

    def test_immutable_saved_results_archiving_and_reproducible_zip(self):
        entry = self.upload()
        endpoint = self.root + "/analyses"
        input_data = {"datasetId": entry["id"], "spec": {"method": "descriptive", "columns": {"y": "value"}}}
        first = self.client.post(endpoint, headers=HEADERS, json=input_data)
        self.assertEqual(first.status_code, 201, first.text)
        analysis = first.json()
        self.assertEqual(analysis["result"]["metrics"][0]["value"], 2)
        again = self.client.post(endpoint, headers=HEADERS, json=input_data)
        self.assertEqual((again.status_code, again.json()["id"], len(self.calls)), (200, analysis["id"], 1))
        dataset = self.root + "/datasets/" + entry["id"]
        self.assertTrue(self.client.patch(dataset, headers=HEADERS, json={"archived": True}).json()["archived"])
        self.assertEqual(self.client.post(endpoint, headers=HEADERS, json=input_data).status_code, 409)
        export = endpoint + "/" + analysis["id"] + "/export"
        one = self.client.get(export, headers=HEADERS)
        two = self.client.get(export, headers=HEADERS)
        self.assertEqual(one.content, two.content)
        with ZipFile(io.BytesIO(one.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["datasetDigest"], sha256(SOURCE))
            self.assertEqual(archive.read("original-source.txt"), SOURCE)
            self.assertIn(b"'=Fixture", archive.read("results.csv"))
            self.assertTrue(all(sha256(archive.read(path)) == digest for path, digest in manifest["files"].items()))
        self.assertEqual(self.client.get(export, headers={**HEADERS, "X-Workspace-Token": "f" * 64}).status_code, 404)

    def test_csv_keeps_exported_text_inert_without_changing_numeric_values(self):
        for text in ("\u00a0=Label", "\uFEFF＠Label", "\nLabel", "\tLabel"):
            self.assertEqual(safe_cell(text), "'" + text)
        self.assertEqual(safe_cell("mg/L"), "mg/L")
        self.assertEqual(safe_cell(-2.5), -2.5)

    def test_gemini_selects_grounded_statements_after_consent_and_reopens_without_another_call(self):
        entry = self.upload()
        base = self.root + "/analyses"
        analysis = self.client.post(base, headers=HEADERS, json={
            "datasetId": entry["id"], "spec": {"method": "descriptive", "columns": {"y": "value"}},
        }).json()
        run = base + "/" + analysis["id"]
        original = self.client.get(run + "/export", headers=HEADERS).content
        path = run + "/interpret"
        self.assertEqual(self.client.post(path, headers=HEADERS, json={"shareWithAi": 1}).status_code, 403)
        self.assertEqual(self.ai_calls, [])
        self.ai_answer = {"selected": ["choice-8"], "claim": "Invented result"}
        self.assertEqual(self.client.post(path, headers=HEADERS, json={"shareWithAi": True}).status_code, 502)
        self.assertNotIn("interpretation", self.client.get(run, headers=HEADERS).json())
        self.ai_answer = {"selected": ["choice-1"]}
        selected = self.client.post(path, headers=HEADERS, json={"shareWithAi": True})
        self.assertEqual(selected.status_code, 200, selected.text)
        self.assertEqual(selected.json()["statements"][0]["metricId"], "g1-mean")
        payload = self.ai_calls[-1]
        packet = json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(set(packet), {"method", "choices"})
        self.assertEqual(set(packet["choices"]["choice-1"]), {"metricId", "estimate", "theme", "explanation"})
        self.assertEqual(packet["choices"]["choice-1"]["estimate"], 2)
        self.assertNotIn(entry["name"], json.dumps(payload))
        self.assertNotIn("=Fixture", json.dumps(payload))
        saved = self.client.get(run, headers=HEADERS).json()
        self.assertEqual(saved["result"], analysis["result"])
        self.assertEqual(saved["interpretation"], selected.json())
        self.assertEqual(self.client.post(path, headers=HEADERS, json={"shareWithAi": True}).json(), selected.json())
        self.assertEqual(len(self.ai_calls), 2)
        self.assertEqual(self.client.get(run + "/export", headers=HEADERS).content, original)

    def test_unsupported_chart_evidence_is_rejected(self):
        entry = self.upload()
        self.bad_chart_row = True
        response = self.client.post(self.root + "/analyses", headers=HEADERS, json={
            "datasetId": entry["id"], "spec": {"method": "descriptive", "columns": {"y": "value"}},
        })
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.client.get(self.root, headers=HEADERS).json()["analyses"], [])

    def test_disconnect_stops_computation_and_frees_the_workspace_slot(self):
        entry = self.upload()
        payload = {"datasetId": entry["id"], "spec": {"method": "descriptive", "columns": {"y": "value"}}}
        path = self.root + "/analyses"

        async def disconnect_call():
            self.processor_started = asyncio.Event()
            self.processor_cancelled = asyncio.Event()
            self.wait_for_cancellation = True
            headers = [(name.lower().encode(), value.encode()) for name, value in HEADERS.items()]
            headers.append((b"content-type", b"application/json"))
            before_body = True
            status = []
            scope = {"type": "http", "http_version": "1.1", "asgi": {"version": "3.0"}, "method": "POST", "scheme": "http",
                     "path": path, "raw_path": path.encode(), "headers": headers, "query_string": b"",
                     "server": ("testserver", 80), "client": ("127.0.0.1", 10000)}

            async def receive():
                nonlocal before_body
                if before_body:
                    before_body = False
                    return {"type": "http.request", "body": json.dumps(payload).encode()}
                await self.processor_started.wait()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.application), base_url="http://testserver") as peer:
                    concurrent = await peer.post(path, headers=HEADERS, json=payload)
                    self.assertEqual(concurrent.status_code, 429)
                return {"type": "http.disconnect"}

            async def send(message):
                if message["type"] == "http.response.start":
                    status.append(message["status"])

            try:
                await asyncio.wait_for(self.application(scope, receive, send), timeout=3)
                self.assertTrue(self.processor_cancelled.is_set())
                self.assertEqual(status, [499])
            finally:
                self.wait_for_cancellation = False

        self.client.portal.call(disconnect_call)
        self.assertEqual(self.client.get(self.root, headers=HEADERS).json()["analyses"], [])
        self.assertEqual(self.client.post(path, headers=HEADERS, json=payload).status_code, 201)
