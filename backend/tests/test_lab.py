import asyncio
import base64
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.core import APIError, compact_json, sha256
from backend.app.jobs import new_job, source_bundle
from backend.app.lab.model import formulation
from backend.app.lab.storage import serialize_entry
from backend.app.main import create_app
from backend.app.science_storage import ScientificJobs

TOKEN = "c" * 64
OWNER = sha256(TOKEN)
HEADERS = {"X-Workspace-Token": TOKEN, "X-Research-Project": "spectra"}
BASE = "/api/lab/projects/spectra"
CSV = b"plate,absorbance\nA,0.25\nB,0.75\n"
SOURCE = {"source": "upload", "authorized": True, "name": "inert-optical-study.csv",
          "data": base64.b64encode(CSV).decode()}
COMPOSITION = {"batchSize": {"amount": "0.02", "unit": "kg"}, "ingredients": [
    {"name": "Synthetic tracer", "role": "Active ingredient", "amount": "2000", "unit": "mg"},
    {"name": "Glass reference beads", "role": "Excipient", "amount": "18", "unit": "g"},
]}
PLAN = {"fields": {"objective": "Compare documented optical readings.", "design": "Compare archived reference observations.",
                   "dependentVariables": "Recorded absorbance", "replicates": 2}}


async def seed(settings):
    store = ScientificJobs(settings, None)
    result = {}
    asset = {"id": "file-1", "name": SOURCE["name"], "sha256": sha256(CSV), "size": len(CSV), "mediaType": "text/csv"}
    for project in ("spectra", "other"):
        doc_row = new_job(OWNER, project, "document", "Synthetic optical measurements", {"files": [asset]}, ["fixture", project])
        doc_row["input_bytes"] = len(CSV)
        document = await store.create(doc_row)
        source_bundle(settings.scientific_directory, document, [{"id": asset["id"], "name": asset["name"], "data": SOURCE["data"]}])
        reading = {"id": "m1", "metric": "Absorbance", "value": 0.25, "originalValue": "0.25", "unit": "1",
                   "dataKind": "measured", "verificationStatus": "source-matched",
                   "evidence": {"sourceId": "synthetic", "location": {"fileId": "file-1", "fileName": asset["name"],
                                "line": 2, "sha256": asset["sha256"]}, "quote": "Example data"}}
        await store.patch(document, {"status": "completed", "result": {"measurements": [reading]}})
        report = await store.create(new_job(OWNER, project, "report", "Synthetic optical report", {}, ["fixture", project]))
        await store.patch(report, {"status": "completed", "result": {"documentIds": [document["id"]]}})
        figure = await store.create(new_job(OWNER, project, "figure", "Synthetic chart", {}, ["fixture", project]))
        await store.patch(figure, {"status": "completed", "result": {"digitizations": [
            {"revision": 4, "kind": "digitized-estimate", "series": [],
             "evidence": {"title": "Calibration fixture", "caption": "Protected excerpt", "location": {"page": 1}}}
        ]}})
        result[project] = {"document": document["id"], "report": report["id"], "figure": figure["id"]}
    return result


class Formulations(unittest.TestCase):
    def test_original_units_and_exact_weight_fractions(self):
        original, calculated = formulation(COMPOSITION, [])
        self.assertEqual(original["batchSize"], COMPOSITION["batchSize"])
        self.assertEqual(calculated["knownTotalGrams"], "20")
        self.assertTrue(calculated["matchesBatchSize"])
        self.assertEqual(calculated["ingredients"], [{"grams": "2", "weightPercent": "10"}, {"grams": "18", "weightPercent": "90"}])

    def test_incompatible_units_and_incomplete_amounts(self):
        for amount, unit in [("1", "mL"), ("1", "mmol"), ("-1", "mg"), ("NaN", "mg"), ("0", "g"), ("4e10", "g")]:
            with self.subTest(amount=amount, unit=unit), self.assertRaises(APIError):
                formulation({"ingredients": [{**COMPOSITION["ingredients"][0], "amount": amount, "unit": unit}]}, [])
        _original, report = formulation({"ingredients": [{**COMPOSITION["ingredients"][0], "amount": ""}]}, [])
        self.assertFalse(report["complete"])
        self.assertIsNone(report["ingredients"][0]["weightPercent"])


class LabHTTP(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings.load({
            "SCRAPETX_PYTHON_SCIENCE": "1", "SCIENTIFIC_SERVICE_TOKEN": "s" * 32,
            "SCIENTIFIC_SERVICE_URL": "http://127.0.0.1:9191", "SCRAPETX_LEGACY_URL": "http://127.0.0.1:9192",
            "SCRAPETX_INTERNAL_TOKEN": "p" * 32, "AI_PROVIDER": "google",
            "AI_MODEL": "test-fixture", "AI_API_KEY": "mock-key",
        }, temp)
        self.ids = asyncio.run(seed(self.settings))
        self.ai_calls = []
        self.rendered = []

        async def service(request):
            packet = json.loads(request.content) if request.content else {}
            if request.url.host == "generativelanguage.googleapis.com":
                self.ai_calls.append(packet)
                return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
                    "parts": [{"text": '{"selected":["choice-1"]}'}],
                }}]})
            if request.url.path == "/v1/health":
                return httpx.Response(200, json={"statistics": "1.0.0"})
            self.assertEqual(request.url.path, "/v1/statistics")
            return httpx.Response(200, json={"engineVersion": "1.0.0", "libraries": {"numpy": "fixture"}, "spec": packet["spec"],
                "label": "Descriptive statistics", "metrics": [{"id": "g1-mean", "label": "Mean", "value": 0.5, "unit": "1", "rows": [0, 1]}],
                "preprocessing": {"usedRows": [0, 1], "missingRows": []},
                "chart": {"type": "scatter", "points": [{"row": 0, "x": 0, "y": 0.25}, {"row": 1, "x": 1, "y": 0.75}]},
                "details": {}, "warnings": []})

        async def compatibility(request):
            self.assertEqual(request.headers.get("X-Scrapetx-Internal"), "p" * 32)
            self.assertEqual(request.url.path, "/api/export/document")
            self.rendered.append(json.loads(request.content))
            return httpx.Response(200, content=b"PK\x03\x04unit-fixture")

        self.new_app = lambda: create_app(self.settings, service_transport=httpx.MockTransport(service),
                                          compatibility_transport=httpx.MockTransport(compatibility))
        self.client = self.enterContext(TestClient(self.new_app()))
        for project in ("spectra", "other"):
            self.client.put("/api/records/projects/" + project, headers=HEADERS,
                            json={"type": "research-project", "title": "Optical characterisation"})
        response = self.client.post("/api/lab/identity/bootstrap", headers=HEADERS, json={"label": "Lab owner"})
        self.assertEqual(response.status_code, 201, response.text)
        self.owner = {**HEADERS, "X-Lab-Token": response.json()["key"]}
        self.reviewer, self.reviewer_id = self.issue("Independent reviewer", "reviewer")
        self.researcher, self.researcher_id = self.issue("Study author", "researcher")

    def issue(self, label, role):
        response = self.client.post("/api/lab/identities", headers=self.owner, json={"label": label, "role": role})
        self.assertEqual(response.status_code, 201, response.text)
        return {**HEADERS, "X-Lab-Token": response.json()["key"]}, response.json()["actor"]["id"]

    def create(self, kind, data, *, title=None, headers=None):
        request = {"id": uuid4().hex, "kind": kind, "title": title or "Recorded " + kind, "data": data}
        response = self.client.post(BASE + "/records", headers=headers or self.owner, json=request)
        self.assertEqual(response.status_code, 201, response.text)
        return BASE + "/records/" + request["id"], response.json(), request

    def patch(self, path, expected, action, *, headers=None, status=201, **data):
        response = self.client.patch(path, headers=headers or self.owner,
                                     json={"expectedRevision": expected, "action": action, **data})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def approve(self, path, expected):
        return self.patch(path, expected, "review", headers=self.reviewer, decision="approve",
                          note="Independent review of the recorded inputs.")

    def test_identity_project_isolation_and_revocation(self):
        self.assertEqual(self.client.get(BASE, headers=HEADERS).status_code, 401)
        self.assertEqual(self.client.get(BASE, headers={**self.owner, "X-Research-Project": "other"}).status_code, 404)
        self.assertEqual(self.client.get(BASE, headers={**self.owner, "X-Workspace-Token": "d" * 64}).status_code, 401)
        self.assertEqual(self.client.post("/api/lab/identity/bootstrap", headers=HEADERS, json={"label": "Another"}).status_code, 409)
        self.assertEqual(self.client.get("/api/lab/identities", headers=self.reviewer).status_code, 403)
        members = self.client.get("/api/lab/identities", headers=self.owner).json()["members"]
        self.assertTrue(all("secret_hash" not in row for row in members))
        path, _, request = self.create("sample", {"fields": {"sampleId": "OPT-1"}}, headers=self.researcher)
        self.assertEqual(self.client.get(path.replace("/spectra/", "/other/"), headers={**self.owner, "X-Research-Project": "other"}).status_code, 404)
        self.assertEqual(self.client.post(BASE + "/records", headers=self.reviewer, json=request).status_code, 403)
        self.assertEqual(self.client.delete("/api/lab/identities/" + self.researcher_id, headers=self.owner).status_code, 200)
        self.assertEqual(self.client.get(path, headers=self.researcher).status_code, 401)
        self.assertEqual(self.client.get(path, headers=self.owner).json()["version"]["entry"]["actor"]["id"], self.researcher_id)

    def test_concurrency_idempotency_and_restart(self):
        path, saved, command = self.create("milestone", {})
        repeat = self.client.post(BASE + "/records", headers=self.owner, json=command)
        self.assertEqual((repeat.status_code, repeat.json()["reused"]), (200, True))
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda i: self.client.patch(path, headers=self.owner, json={
                "expectedRevision": 1, "action": "edit", "title": "Revision " + str(i),
            }), range(4)))
        self.assertEqual(sorted(item.status_code for item in responses), [201, 409, 409, 409])
        self.assertEqual(self.client.get(path + "/revisions/1", headers=self.owner).json()["version"]["digest"], saved["version"]["digest"])
        with TestClient(self.new_app()) as restarted:
            current = restarted.get(path, headers=self.owner).json()["version"]
            self.assertEqual(current["revision"], 2)
            self.assertEqual(current["previous_digest"], saved["version"]["digest"])
            self.assertEqual(sha256(serialize_entry(current["entry"])), current["digest"])

    def test_experiment_protocol_reviews_observations_and_corrections(self):
        protocol, _, packet = self.create("protocol", {"fields": {"purpose": "Read the existing reference file."},
                                                       "steps": ["Inspect the supplied reference rows."]})
        self.patch(protocol, 1, "submit")
        self.patch(protocol, 2, "review", decision="approve", note="Own review", status=403)
        reviewed = self.approve(protocol, 2)["version"]
        path, first, _ = self.create("experiment", {**PLAN, "protocol": {"id": packet["id"], "revision": 3}})
        self.assertEqual(first["version"]["entry"]["data"]["protocol"]["digest"], reviewed["digest"])
        self.patch(protocol, 3, "reopen")
        self.patch(protocol, 4, "edit", data={"steps": ["Record provenance before comparing reference rows."]})
        self.patch(path, 1, "start", status=409)
        self.patch(path, 1, "submit_design")
        self.approve(path, 2)
        self.patch(path, 3, "start")
        self.patch(path, 4, "complete", status=422)
        self.patch(path, 4, "edit", data={"fields": {"controls": "Unreviewed change"}}, status=409)
        observation = {"note": "Read from the synthetic plate file.", "value": "0.25", "unit": "1"}
        observed = self.patch(path, 4, "observe", observation=observation)["version"]["entry"]["data"]["observations"][0]
        self.patch(path, 5, "complete")
        fixed = self.patch(path, 6, "correct", observation={
            **observation, "value": "0.26", "corrects": observed["id"], "reason": "Recorded a transcription correction.",
        })["version"]["entry"]["data"]
        self.assertEqual([row["value"] for row in fixed["observations"]], ["0.25", "0.26"])
        self.assertEqual(fixed["observations"][1]["corrects"], observed["id"])
        self.assertEqual(fixed["protocol"]["revision"], 3)
        self.assertEqual(len(self.client.get(path + "/revisions", headers=self.owner).json()["revisions"]), 7)

    def test_formulation_comparison_rejects_ambiguous_dimension(self):
        route, first, initial = self.create("formulation", {"composition": COMPOSITION})
        self.patch(route, 1, "edit", data={"composition": {"batchSize": {"amount": "2", "unit": "mL"}}}, status=422)
        changed = {**COMPOSITION, "batchSize": {"amount": "21", "unit": "g"}}
        self.patch(route, 1, "edit", data={"composition": changed})
        self.patch(route, 2, "submit", status=422)
        comparison = self.client.post(BASE + "/compare", headers=self.owner, json={
            "formulations": [{"id": initial["id"], "revision": index} for index in (1, 2)],
        })
        self.assertEqual(comparison.status_code, 200, comparison.text)
        self.assertEqual([row["calculation"]["matchesBatchSize"] for row in comparison.json()["formulations"]], [True, False])
        self.assertEqual(first["version"]["entry"]["data"]["calculation"]["knownTotalGrams"], "20")

    def test_editor_cannot_review_their_own_contribution(self):
        route, _, _ = self.create("protocol", {"fields": {"purpose": "Record the source file."},
                                               "steps": ["Inspect the source references."]}, headers=self.researcher)
        self.patch(route, 1, "edit", data={"fields": {"scope": "Only the supplied calibration fixture."}})
        self.patch(route, 2, "submit", headers=self.researcher)
        self.patch(route, 3, "review", decision="approve", note="Contributor review is disallowed.", status=403)
        self.approve(route, 3)

    def test_traceable_reports_graph_and_consent(self):
        ids = self.ids["spectra"]
        stats = "/api/scientific/statistics/" + ids["report"]
        dataset = self.client.post(stats + "/datasets", headers=HEADERS, json=SOURCE)
        self.assertEqual(dataset.status_code, 201, dataset.text)
        dataset_id = dataset.json()["id"]
        analysis = self.client.post(stats + "/analyses", headers=HEADERS, json={
            "datasetId": dataset_id, "spec": {"method": "descriptive"},
        })
        self.assertEqual(analysis.status_code, 201, analysis.text)
        path, saved, record = self.create("experiment", {**PLAN, "links": [
            {"kind": "analysis", "parentId": ids["report"], "id": analysis.json()["id"]},
            {"kind": "measurement", "parentId": ids["document"], "id": "m1"},
            {"kind": "file", "parentId": ids["document"], "id": "file-1"},
            {"kind": "digitized", "parentId": ids["figure"], "id": "4"},
        ]})
        links = saved["version"]["entry"]["data"]["links"]
        self.assertEqual(links[1]["details"]["evidence"]["location"]["line"], 2)
        self.assertNotIn("quote", links[1]["details"]["evidence"])
        self.patch(path, 1, "edit", data={"links": [{"kind": "document", "id": self.ids["other"]["document"]}]}, status=404)
        assistant = path + "/assistant"
        checklist = self.client.post(assistant, headers=self.owner, json={"revision": 1})
        self.assertEqual(checklist.status_code, 200)
        self.assertEqual([row["value"] for row in checklist.json()["comparison"]], ["0.25"])
        self.assertEqual(checklist.json()["comparison"][0]["sourceKey"], links[1]["key"])
        self.assertEqual(self.client.post(assistant, headers=self.owner, json={"revision": 1, "analysisKey": links[0]["key"]}).status_code, 403)
        self.assertEqual(self.ai_calls, [])
        generated = self.client.post(assistant, headers=self.owner, json={"revision": 1, "analysisKey": links[0]["key"], "shareWithAi": True})
        self.assertEqual(generated.status_code, 200, generated.text)
        self.assertNotIn("Compare documented optical readings", json.dumps(self.ai_calls))
        self.assertEqual(generated.json()["sourceHref"], links[0]["href"])
        graph = self.client.get(BASE + "/graph?depth=2", headers=self.owner)
        self.assertEqual(graph.status_code, 200, graph.text)
        edge = next(row for row in graph.json()["edges"] if row["predicate"] == "cites-source")
        self.assertIn("proposed", edge["categories"])
        self.assertFalse(edge["established"])
        detail = self.client.get(BASE + "/graph?edge=" + edge["id"], headers=self.owner)
        self.assertEqual(detail.json()["evidence"][0]["source"]["location"]["sha256"], saved["version"]["digest"])
        self.assertEqual(self.client.get(BASE + "/graph?format=csv", headers=self.owner).status_code, 200)
        self.assertEqual(self.client.get(BASE + "/graph?format=json", headers=HEADERS).status_code, 401)
        report, _, _ = self.create("report", {"related": [{"id": record["id"], "revision": 1}],
                                               "fields": {"objective": "Reopen exact synthetic observations."}})
        exported = self.client.get(report + "/exports/zip", headers=self.owner)
        self.assertEqual(exported.status_code, 200, exported.text if not exported.is_success else "")
        with ZipFile(io.BytesIO(exported.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["omissions"], [])
            for name, digest in manifest["files"].items():
                self.assertEqual(sha256(archive.read(name)), digest)
            self.assertEqual(archive.read(f"datasets/{dataset_id}/original.csv"), CSV)
            self.assertIn(f"records/{record['id']}-v1.json", archive.namelist())
            self.assertNotIn(b"Protected excerpt", archive.read(f"digitized/{ids['figure']}-4.json"))
        self.assertEqual(self.client.get(report + "/exports/docx", headers=self.owner).status_code, 200)
        self.assertIn("## Statistical analysis", self.rendered[0]["content"])
        self.assertEqual(self.client.get(report + "/exports/md", headers=HEADERS).status_code, 401)


if __name__ == "__main__":
    unittest.main()
