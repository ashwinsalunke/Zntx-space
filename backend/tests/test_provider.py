import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.ai import AIConfig, usage_estimate
from backend.app.config import Settings
from backend.app.main import create_app

KEY = "s" * 48
SECRET = "provider-test-key"
AUTH = {"Authorization": "Bearer " + KEY}
SYSTEM = {"parts": [{"text": "Summarize this supplied academic passage."}]}
PAYLOAD = {"systemInstruction": SYSTEM, "contents": [{"role": "user", "parts": [{"text": "A calibration was recorded."}]}],
           "generationConfig": {"candidateCount": 1, "maxOutputTokens": 3500,
                                "responseMimeType": "application/json", "responseJsonSchema": {"type": "object"}}}


def environment(**extras):
    return Settings.load({"AI_PROVIDER": "google", "AI_MODEL": "models/test-primary",
                          "AI_API_KEY": SECRET, "SCRAPETX_INTERNAL_TOKEN": KEY, **extras})


class ProviderTests(unittest.TestCase):
    def test_static_target_shape_and_authenticated_retry(self):
        calls = []

        def fake(request):
            calls.append(request.url.path)
            self.assertEqual(request.url.host, "generativelanguage.googleapis.com")
            self.assertEqual(request.headers["x-goog-api-key"], SECRET)
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(json.loads(request.content), PAYLOAD)
            if "primary" in request.url.path:
                return httpx.Response(503, json={"error": "private response"})
            return httpx.Response(200, json={"candidates": [], "usageMetadata": {"promptTokenCount": 5}})

        app = create_app(environment(AI_FALLBACK_MODEL="test-secondary"), service_transport=httpx.MockTransport(fake))
        with TestClient(app) as client:
            packet = {"operation": "capacity", "payload": PAYLOAD}
            self.assertEqual(client.post("/internal/v1/ai", json=packet).status_code, 401)
            self.assertEqual(calls, [])
            self.assertEqual(client.post("/internal/v1/ai", headers=AUTH,
                                         json={**packet, "url": "https://unrelated.example"}).status_code, 400)
            response = client.post("/internal/v1/ai", headers=AUTH, json=packet)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["x-scrapetx-attempts"], "3")
            self.assertEqual(response.headers["x-scrapetx-alternate"], "1")
        self.assertEqual(calls, ["/v1beta/models/test-primary:generateContent"] * 2 + ["/v1beta/models/test-secondary:generateContent"])

    def test_no_quota_retry_or_upstream_detail(self):
        count = 0

        def fake(_request):
            nonlocal count
            count += 1
            return httpx.Response(429, json={"details": SECRET})

        with TestClient(create_app(environment(), service_transport=httpx.MockTransport(fake))) as client:
            response = client.post("/internal/v1/ai", headers=AUTH, json={"operation": "capacity", "payload": PAYLOAD})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(count, 1)
        self.assertNotIn(SECRET, response.text)

    def test_invalid_image_and_embedding_never_reach_provider(self):
        def fake(_):
            self.fail("Unvalidated data reached the provider.")

        with TestClient(create_app(environment(), service_transport=httpx.MockTransport(fake))) as client:
            payload = {**PAYLOAD, "contents": [{"role": "user", "parts": [
                {"text": "A calibration."}, {"text": "Selected figure"},
                {"inlineData": {"mimeType": "image/png", "data": "bm90IGEgcG5n"}}]}]}
            self.assertEqual(client.post("/internal/v1/ai", headers=AUTH,
                                         json={"operation": "generate", "payload": payload}).status_code, 400)
            self.assertEqual(client.post("/internal/v1/ai", headers=AUTH,
                                         json={"operation": "embedding", "payload": {"requests": [{"model": "some-model"}]}}).status_code, 400)

    def test_usage_uses_observed_numeric_tokens_or_labeled_estimate(self):
        env = {"SCIENTIFIC_AI_INPUT_USD_PER_MTOK": "1", "SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK": "2"}
        usage = usage_estimate("generation", env, {"usageMetadata": {
            "promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 30}})
        self.assertEqual(usage["estimatedUsd"], .0002)
        self.assertEqual(usage_estimate("generation", env, input_bytes=51)["inputTokenEstimate"], 13)
        self.assertIsNone(usage_estimate("generation", env, success=False)["estimatedUsd"])

    def test_europe_pmc_retries_transient_failure_and_preserves_attempts(self):
        seen = []

        def fake(request):
            seen.append((request.url.host, request.url.path))
            self.assertEqual(request.headers["accept"], "application/json")
            self.assertEqual(request.url.params["query"], "optical calibration")
            if len(seen) == 1:
                raise httpx.ReadTimeout("fixture timeout", request=request)
            if len(seen) == 2:
                return httpx.Response(503, headers={"Retry-After": "0"}, text="provider-only details")
            return httpx.Response(200, json={"hitCount": 0, "resultList": {"result": []}})

        with TestClient(create_app(environment(), service_transport=httpx.MockTransport(fake))) as client:
            response = client.post("/internal/v1/europe-pmc", headers=AUTH, json={"query": "optical calibration"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"]["hitCount"], 0)
            attempts = response.json()["retrieval"]["attempts"]
            self.assertEqual([attempt["code"] for attempt in attempts], ["PROVIDER_TIMEOUT", "PROVIDER_HTTP_ERROR", None])
            self.assertEqual([attempt["backoffMs"] for attempt in attempts[:2]], [350, 700])
            self.assertEqual({host for host, _path in seen}, {"www.ebi.ac.uk"})

    def test_europe_pmc_returns_rights_and_quota_errors_without_retrying(self):
        responses = [httpx.Response(404), httpx.Response(429, headers={"Retry-After": "60"})]

        def fake(_request):
            return responses.pop(0)

        with TestClient(create_app(environment(), service_transport=httpx.MockTransport(fake))) as client:
            not_open = client.post("/internal/v1/europe-pmc", headers=AUTH, json={"pmcid": "PMC123"})
            self.assertEqual(not_open.status_code, 404)
            self.assertEqual(not_open.json()["code"], "FULLTEXT_NOT_AVAILABLE")
            limited = client.post("/internal/v1/europe-pmc", headers=AUTH, json={"query": "optical calibration"})
            self.assertEqual(limited.status_code, 429)
            self.assertEqual(limited.json()["retryAfterMs"], 60000)
            self.assertEqual(len(limited.json()["attempts"]), 1)
            self.assertEqual(responses, [])

    def test_evidence_endpoint_checks_ownership_and_rejects_duplicate_or_unknown_ids(self):
        sources = [{"id": "S1", "abstract": "The calibration sample had a known transmission value."}]
        valid = {"sourceId": "S1", "relation": "supports", "quote": sources[0]["abstract"], "explanation": "Stated directly."}
        data = {"text": json.dumps({"assessments": [valid]}), "sources": sources}
        path = "/internal/v1/evidence"
        with TestClient(create_app(environment())) as client:
            self.assertEqual(client.post(path, json=data).status_code, 401)
            self.assertTrue(client.post(path, headers=AUTH, json=data).json()["assessments"][0]["quoteMatched"])
            for items in ([{**valid, "sourceId": "S9"}], [valid, valid], [{**valid, "quote": "No other readings were recorded."}]):
                failure = client.post(path, headers=AUTH, json={**data, "text": json.dumps({"assessments": items})})
                self.assertEqual(failure.status_code, 502)
                self.assertEqual(failure.json()["code"], "EVIDENCE_MATCH_FAILED")

    def test_semantic_ranking_keeps_private_text_local_and_reuses_public_embeddings(self):
        batches = []

        def fake(request):
            self.assertTrue(request.url.path.endswith(":batchEmbedContents"))
            batch = json.loads(request.content)["requests"]
            batches.append([item["content"]["parts"][0]["text"] for item in batch])
            return httpx.Response(200, json={"embeddings": [{"values": [1.0] + [0.0] * 767} for _ in batch]})

        values = environment().values
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load(values, Path(directory))
            app = create_app(settings, service_transport=httpx.MockTransport(fake))
            data = {"query": "optical calibration", "workspace": "a" * 64, "project": "b" * 64,
                    "external": True, "embeddingSignature": AIConfig.load(values).embedding_signature,
                    "studies": [{"id": "public", "title": "Calibration", "text": "PRIVATE calibration notes", "publicText": "Public calibration abstract"},
                                {"id": "private", "title": "Local notes", "text": "PRIVATE local notes", "publicText": ""}]}
            with TestClient(app) as client:
                local = client.post("/internal/v1/rank", headers=AUTH, json={**data, "external": False}).json()
                self.assertEqual(local["usage"]["external"], "off")
                self.assertEqual(batches, [])
                stale = client.post("/internal/v1/rank", headers=AUTH, json={**data, "embeddingSignature": "different"})
                self.assertEqual(stale.status_code, 409)
                self.assertEqual(batches, [])
                cold = client.post("/internal/v1/rank", headers=AUTH, json=data).json()
                warm = client.post("/internal/v1/rank", headers=AUTH, json=data).json()
                self.assertEqual(batches, [[data["query"], "Public calibration abstract"]])
                self.assertEqual(cold["usage"]["external"], "used")
                self.assertIsNotNone(cold["ranks"]["public"]["semanticRank"])
                self.assertIsNone(cold["ranks"]["private"]["semanticRank"])
                self.assertEqual(len(cold["receipts"]), 1)
                self.assertEqual(warm["usage"]["semanticCacheHits"], 2)
                self.assertEqual(warm["receipts"], [])
                client.post("/internal/v1/rank", headers=AUTH, json={**data, "project": "c" * 64})
                self.assertEqual(len(batches), 2)
