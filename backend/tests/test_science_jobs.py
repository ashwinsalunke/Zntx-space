import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.ai import AIProvider
from backend.app.config import Settings
from backend.app.core import APIError, sha256
from backend.app.jobs import JobRunner, new_job, source_bundle
from backend.app.main import create_app
from backend.app.science_storage import ScientificJobs
from backend.app.scientific_report import assemble_report, extraction_signature, validate_extraction

OWNER = "a" * 64
FOREIGN = "b" * 64
KEY = "k" * 48


class NativeJobs(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings = Settings.load({}, Path(self.directory.name))
        self.store = ScientificJobs(self.settings, None)

    async def test_admission_reuses_pending_job_and_enforces_workspace_limit(self):
        runner = JobRunner(self.settings, self.store, None, native=True)
        jobs = [new_job(OWNER, "proj", "molecule", "fixture", {}, [str(i)]) for i in range(5)]
        writes = await asyncio.gather(*(runner.submit(jobs[0]) for _ in range(4)))
        self.assertEqual(sum(reused for _, reused in writes), 3)
        for row in jobs[1:4]:
            await runner.submit(row)
        with self.assertRaisesRegex(APIError, "queue is full"):
            await runner.submit(jobs[4])
        cancelled = await runner.cancel(OWNER, jobs[2]["id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual((await runner.retry(OWNER, jobs[2]["id"], False))["status"], "queued")
        with self.assertRaisesRegex(APIError, "unavailable in your workspace"):
            await runner.cancel(FOREIGN, jobs[0]["id"])

    async def test_active_cancel_aborts_execution_and_records_usage_without_reviving_job(self):
        entered, stopped = asyncio.Event(), asyncio.Event()

        async def execute(_row, progress, usage):
            await progress(20, "Started")
            entered.set()
            try:
                await asyncio.Future()
            finally:
                await usage({"kind": "extraction", "outcome": "unavailable"})
                stopped.set()

        runner = JobRunner(self.settings, self.store, execute, native=True)
        job = new_job(OWNER, "proj", "report", "fixture", {"aiMode": "text"}, [])
        await runner.submit(job)
        runner.start()
        try:
            await asyncio.wait_for(entered.wait(), 3)
            state = await self.store.get(OWNER, job["id"])
            await runner.cancel(OWNER, job["id"])
            await asyncio.wait_for(stopped.wait(), 3)
            self.assertIsNone(await self.store.patch(state, {"stage": "Late result"}))
            saved = await self.store.get(OWNER, job["id"])
            self.assertEqual(saved["status"], "cancelled")
            self.assertEqual(saved["usage_log"][0]["attempt"], 1)
            with self.assertRaisesRegex(APIError, "same AI sharing permission"):
                await runner.retry(OWNER, job["id"], False)
        finally:
            await runner.close()

    async def test_unavailable_adapter_leaves_delegated_work_queued_without_spending_attempt(self):
        ready = asyncio.Event()
        executed = []

        async def delegate_ready():
            return ready.is_set()

        async def execute(row, _progress, _usage):
            executed.append(row["kind"])
            return {"title": row["title"]}

        runner = JobRunner(self.settings, self.store, execute, native=True, delegate_ready=delegate_ready)
        document = new_job(OWNER, "proj", "document", "Dataset", {}, [])
        molecule = new_job(OWNER, "proj", "molecule", "Fixture structure", {}, [])
        await runner.submit(document)
        await runner.submit(molecule)

        async def wait_for_completion(job):
            async with asyncio.timeout(3):
                while True:
                    row = await self.store.get(OWNER, job["id"])
                    if row["status"] == "completed":
                        return row
                    await asyncio.sleep(.025)

        runner.start()
        try:
            await wait_for_completion(molecule)
            queued = await self.store.get(OWNER, document["id"])
            self.assertEqual((queued["status"], queued["attempt"]), ("queued", 0))
            ready.set()
            runner.changed.set()
            self.assertEqual((await wait_for_completion(document))["attempt"], 1)
            self.assertEqual(executed, ["molecule", "document"])
        finally:
            await runner.close()

    async def test_persistent_revision_allows_one_claim_from_separate_connections(self):
        duplicate = ScientificJobs(self.settings, None)
        row = await self.store.create(new_job(OWNER, "proj", "molecule", "Fixture structure", {}, []))
        await duplicate.get(OWNER, row["id"])
        updated = {"status": "running", "attempt": 1, "lease_until": "2032-01-01T00:00:00.000Z"}
        claimed = await asyncio.gather(self.store.patch(row, updated), duplicate.patch(row, updated))
        self.assertEqual(sum(result is not None for result in claimed), 1)
        self.assertEqual((await duplicate.get(OWNER, row["id"]))["attempt"], 1)

    async def test_report_retains_document_links_and_checks_scope(self):
        doc = new_job(OWNER, "proj", "document", "fixture", {}, [])
        doc = await self.store.create(doc)
        await self.store.patch(doc, {"status": "completed", "result": {"sections": [], "figures": []}})
        row = new_job(OWNER, "proj", "report", "Report", {"documentIds": [doc["id"]], "moleculeIds": [], "aiMode": "off"}, [])

        async def no_call(*_args):
            self.fail("Report called AI without permission")

        async def progress(_value, _label):
            pass

        report = await assemble_report(row, self.store, None, progress, no_call)
        self.assertEqual(report["documentIds"], [doc["id"]])
        with self.assertRaisesRegex(APIError, "same project"):
            await assemble_report({**row, "project_id": "different"}, self.store, None, progress, no_call)

    async def test_report_checks_ai_consent_copies_literal_numbers_and_records_usage(self):
        report_text = "The calibration measured Transmission 61 % in the optical standard."
        doc = await self.store.create(new_job(OWNER, "proj", "document", "fixture", {}, []))
        await self.store.patch(doc, {"status": "completed", "result": {"source": {"title": "Optical standards", "url": ""},
            "sections": [{"title": "Results", "text": report_text, "location": {"page": 5}}], "figures": []}})
        calls, receipts = [], []

        def fake(request):
            calls.append(json.loads(request.content))
            extraction = {"measurements": [{"sourceKey": "T1", "metric": "Transmission", "originalValueAndUnit": "61 %", "quote": report_text},
                                           {"sourceKey": "T1", "metric": "Transmission", "originalValueAndUnit": "6 %", "quote": report_text}],
                          "figureLabels": []}
            return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(extraction)}]}}]})

        async def progress(_value, _label):
            pass

        async def usage(receipt):
            receipts.append(receipt)

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            ai = AIProvider({"AI_PROVIDER": "google", "AI_MODEL": "fixture", "AI_API_KEY": "fixture"}, client)
            data = {"documentIds": [doc["id"]], "moleculeIds": [], "aiMode": "text", "aiSignature": extraction_signature(ai)}
            row = new_job(OWNER, "proj", "report", "Report", data, [])
            with self.assertRaisesRegex(APIError, "authorize sharing"):
                await assemble_report(row, self.store, ai, progress, usage)
            self.assertEqual(calls, [])
            data["consent"] = {"provider": "google", "scope": "text", "at": "2026-12-04T00:00:00Z"}
            extracted = await assemble_report(row, self.store, ai, progress, usage)
        self.assertEqual(extracted["omitted"], 1)
        self.assertEqual(extracted["measurements"][0]["value"], 61)
        self.assertEqual(extracted["measurements"][0]["evidence"]["location"]["page"], 5)
        self.assertEqual(extracted["measurements"][0]["verificationStatus"], "needs-review")
        self.assertEqual(len(receipts), 1)
        self.assertEqual(calls[0]["generationConfig"]["responseMimeType"], "application/json")

    def test_document_bundle_cannot_change_canonical_hash(self):
        raw = b"value,unit\n1,s\n"
        manifest = [{"id": "file-1", "name": "fixture.csv", "sha256": sha256(raw), "size": len(raw)}]
        row = {**new_job(OWNER, "proj", "document", "fixture", {"files": manifest}, []), "input_bytes": len(raw)}
        files = [{"id": "file-1", "name": "fixture.csv", "data": base64.b64encode(raw).decode()}]
        source_bundle(self.settings.scientific_directory, row, files)
        path = self.settings.scientific_directory / "originals" / OWNER / (row["id"] + ".json")
        self.assertEqual(json.loads(path.read_bytes()), files)
        with self.assertRaisesRegex(APIError, "stored digest"):
            source_bundle(self.settings.scientific_directory, row, [{**files[0], "data": "AAAAAAAAAAAAAAAAAAAA"}])
        self.assertEqual(json.loads(path.read_bytes()), files)

    def test_malformed_extraction_has_controlled_error(self):
        with self.assertRaisesRegex(APIError, "invalid scientific extraction"):
            validate_extraction({"figureLabels": []}, {}, {})


class NativeScienceHTTP(unittest.TestCase):
    def test_science_admission_requires_internal_and_workspace_authentication(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load({"SCRAPETX_INTERNAL_TOKEN": KEY, "SCRAPETX_PYTHON_SCIENCE": "1"}, Path(directory))
            with TestClient(create_app(settings)) as client:
                self.assertEqual(client.post("/internal/v1/scientific/submit", json={}).status_code, 401)
                self.assertEqual(client.post("/internal/v1/scientific/submit", headers={"Authorization": "Bearer " + KEY}, json={}).status_code, 400)
                self.assertEqual(client.get("/api/scientific/jobs").status_code, 401)
                headers = {"X-Workspace-Token": OWNER}
                self.assertEqual(client.get("/api/scientific/jobs", headers=headers).json(), {"jobs": []})
                self.assertEqual(client.get("/api/scientific/status", headers=headers).json()["configured"], False)
                self.assertEqual(client.get("/api/scientific/jobs/" + "A" * 64, headers=headers).status_code, 400)
                self.assertEqual(client.post("/_private/scientific/execute", json={}).status_code, 404)
