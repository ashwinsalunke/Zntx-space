import json
import unittest

import httpx
from fastapi.testclient import TestClient

from backend.app.ai import usage_estimate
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
