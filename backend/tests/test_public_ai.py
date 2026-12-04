import json
import unittest

import httpx
from fastapi.testclient import TestClient

from backend.app.ai_tasks import validate_request, validate_response
from backend.app.config import Settings
from backend.app.core import APIError
from backend.app.main import create_app


def completion(value):
    return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": value}]}}]})


SOURCE = {"id": "S7", "title": "Optical calibration", "url": "https://example.com/research", "abstract": "The optical calibration control measured 61 percent transmission."}
BODY = {"task": "synthesis", "prompt": "Summarize the optical calibration.", "evidence": [SOURCE]}
CONFIG = {"AI_PROVIDER": "google", "AI_MODEL": "private-fixture-model", "AI_API_KEY": "fixture-only", "AI_FALLBACK_MODEL": "private-fallback"}


class PythonAICompatibility(unittest.TestCase):
    def test_consent_capacity_and_citation_repair_keep_original_evidence(self):
        calls = []

        def provider(request):
            calls.append(json.loads(request.content))
            if len(calls) == 1:
                return httpx.Response(503)
            return completion("Observation [[cite:unknown]]." if len(calls) == 2 else "Observation [cite: S7].")

        app = create_app(Settings.load(CONFIG), service_transport=httpx.MockTransport(provider))
        with TestClient(app) as client:
            blocked = client.post("/api/ai/generate", json={**BODY, "evidence": [{**SOURCE, "kind": "pdf-page", "url": "", "page": 7}]})
            self.assertEqual(blocked.json()["code"], "SOURCE_CONSENT_REQUIRED")
            self.assertEqual(calls, [])
            reply = client.post("/api/ai/generate", json=BODY)
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.json()["text"], "Observation [[cite:S7]].")
            self.assertEqual(reply.json()["citations"], [SOURCE])
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0]["contents"], calls[2]["contents"])
            self.assertIn("failed citation validation", calls[2]["systemInstruction"]["parts"][0]["text"])
            self.assertNotIn("private-fixture-model", client.get("/api/ai/status").text)

    def test_alternate_consumes_remaining_budget(self):
        paths = []

        def provider(request):
            paths.append(request.url.path)
            return httpx.Response(503) if len(paths) < 3 else completion("Observation [[cite:unknown]].")

        with TestClient(create_app(Settings.load(CONFIG), service_transport=httpx.MockTransport(provider))) as client:
            rejected = client.post("/api/ai/generate", json=BODY)
            self.assertEqual(rejected.status_code, 502)
            self.assertEqual(rejected.json()["code"], "UNVERIFIED_AI_CITATION")
            self.assertEqual(len(paths), 3)
            self.assertTrue(paths[2].endswith("private-fallback:generateContent"))

    def test_private_credentials_and_quota_errors_are_redacted(self):
        def provider(_request):
            return httpx.Response(429, text="fixture-only")

        with TestClient(create_app(Settings.load(CONFIG), service_transport=httpx.MockTransport(provider))) as client:
            rejected = client.post("/api/ai/generate", json=BODY)
            self.assertEqual(rejected.status_code, 429)
            self.assertEqual(rejected.json()["code"], "AI_PROVIDER_ERROR")
            self.assertNotIn("fixture-only", rejected.text)

    def test_citation_groups_do_not_accept_ranges_or_rename_identifiers(self):
        task, prompt, sources = validate_request({**BODY, "evidence": [{**SOURCE, "id": "2"}, SOURCE]})
        text, citations, _diagram = validate_response(task, "Strength [[cite:2; S7]].", prompt, sources)
        self.assertEqual(text, "Strength [[cite:2]] [[cite:S7]].")
        self.assertEqual([item["id"] for item in citations], ["2", "S7"])
        for fake in ("S2", "2–7", "S7, 4"):
            with self.assertRaisesRegex(APIError, "identifier that was not supplied"):
                validate_response(task, "Strength [cite:" + fake + "].", prompt, sources)
