import asyncio
import base64
import json
import time
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.ai import AIConfig, usage_estimate
from backend.app.config import Settings
from backend.app.europe_pmc import EuropePMC, EuropeRequest, OAI_SOURCE
from backend.app.main import create_app

KEY = "s" * 48
SECRET = "provider-test-key"
AUTH = {"Authorization": "Bearer " + KEY}
SYSTEM = {"parts": [{"text": "Summarize this supplied academic passage."}]}
PAYLOAD = {"systemInstruction": SYSTEM, "contents": [{"role": "user", "parts": [{"text": "A calibration was recorded."}]}],
           "generationConfig": {"candidateCount": 1, "maxOutputTokens": 3500,
                                "responseMimeType": "application/json", "responseJsonSchema": {"type": "object"}}}

OAI_ARTICLE = b"""<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record>
<header><identifier>oai:pubmedcentral.nih.gov:123</identifier><setSpec>pmc-open</setSpec></header>
<metadata><article xmlns="https://jats.nlm.nih.gov/ns/archiving/1.4/" xmlns:xlink="http://www.w3.org/1999/xlink">
<front><article-meta><article-id pub-id-type="pmcid">PMC123</article-id>
<permissions><license xlink:href="https://creativecommons.org/licenses/by/4.0/"><license-p>CC BY 4.0</license-p></license></permissions>
</article-meta></front><body><p>Public passage.</p></body></article></metadata></record></GetRecord></OAI-PMH>"""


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

    def test_europe_pmc_full_text_has_a_longer_read_budget(self):
        timeouts = []

        def fake(request):
            timeouts.append(request.extensions["timeout"]["read"])
            if request.url.path.endswith("fullTextXML"):
                return httpx.Response(200, text="<article/>")
            return httpx.Response(200, json={"resultList": {"result": []}})

        with TestClient(create_app(environment(), service_transport=httpx.MockTransport(fake))) as client:
            for filters in ({"query": "optical calibration"}, {"pmcid": "PMC123"}):
                response = client.post("/internal/v1/europe-pmc", headers=AUTH, json=filters)
                self.assertEqual(response.status_code, 200)
        self.assertEqual(timeouts, [4.8, 22.0])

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

    def test_pmc_open_fallback_keeps_identity_and_provenance(self):
        hosts = []

        def fake(req):
            hosts.append(req.url.host)
            if req.url.host == "www.ebi.ac.uk":
                raise httpx.ReadTimeout("Fixture timeout", request=req)
            self.assertEqual(req.url.path, "/api/oai/v1/mh/")
            self.assertEqual(dict(req.url.params), {"verb": "GetRecord", "identifier": "oai:pubmedcentral.nih.gov:123", "metadataPrefix": "pmc"})
            return httpx.Response(200, content=OAI_ARTICLE)

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
                api = EuropePMC(client, delay=0)
                return await api.retrieve(EuropeRequest(pmcid="PMC123"))

        response = asyncio.run(run())
        parsed = json.loads(response.body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(hosts, ["www.ebi.ac.uk"] * 3 + ["pmc.ncbi.nlm.nih.gov"])
        self.assertEqual(parsed["retrieval"]["source"], OAI_SOURCE)
        self.assertEqual([item["code"] for item in parsed["retrieval"]["attempts"]], ["PROVIDER_TIMEOUT"] * 3 + [None])
        content = base64.b64decode(parsed["data"])
        self.assertTrue(content.startswith(b"<article"))
        self.assertIn(b'<article-id pub-id-type="pmcid">PMC123</article-id>', content)
        self.assertIn(b'xlink:href="https://creativecommons.org/licenses/by/4.0/"', content)
        self.assertNotIn(b"GetRecord", content)

    def test_pmc_open_fallback_refuses_non_reusable_wrong_or_unsafe_xml(self):
        for document, expected, code in [
            (OAI_ARTICLE.replace(b"pmc-open", b"pmc-restricted"), 404, "FULLTEXT_NOT_AVAILABLE"),
            (OAI_ARTICLE.replace(b"PMC123", b"PMC124"), 502, "SOURCE_INVALID_RESPONSE"),
            (OAI_ARTICLE.replace(b"gov:123", b"gov:124"), 502, "SOURCE_INVALID_RESPONSE"),
            (b"<!DOCTYPE a>" + OAI_ARTICLE, 502, "SOURCE_INVALID_RESPONSE"),
        ]:
            with self.subTest(code=code, document=document[:28]):
                def fake(req):
                    return httpx.Response(503) if req.url.host == "www.ebi.ac.uk" else httpx.Response(200, content=document)

                async def run():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
                        return await EuropePMC(client, delay=0).retrieve(EuropeRequest(pmcid="PMC123"))

                response = asyncio.run(run())
                parsed = json.loads(response.body)
                self.assertEqual(response.status_code, expected)
                self.assertEqual(parsed["code"], code)
                self.assertNotIn("data", parsed)

    def test_pmc_open_fallback_is_bounded_and_releases_slots_on_cancellation(self):
        async def run():
            started, cancelled = asyncio.Event(), asyncio.Event()

            async def fake(req):
                if req.url.host == "www.ebi.ac.uk":
                    return httpx.Response(503)
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
                api = EuropePMC(client, delay=0, full_text_seconds=.3)
                timed = await api.retrieve(EuropeRequest(pmcid="PMC123"))
                self.assertEqual(timed.status_code, 504)
                self.assertEqual(json.loads(timed.body)["source"], OAI_SOURCE)
                self.assertTrue(cancelled.is_set())
                started.clear()
                cancelled.clear()
                api.oai_next = 0
                task = asyncio.create_task(api.retrieve(EuropeRequest(pmcid="PMC123")))
                await asyncio.wait_for(started.wait(), 1)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(cancelled.is_set())
                self.assertFalse(api.oai_slot.locked())

        asyncio.run(run())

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


class PublicLiteratureCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_cache_preserves_provenance_and_is_scoped(self):
        calls = []

        def fake(request):
            calls.append(request.url.params["query"])
            self.assertEqual(request.url.params["pageSize"], "12")
            return httpx.Response(200, json={"resultList": {"result": []}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            europe = EuropePMC(client)
            query = EuropeRequest(query="optical calibration")
            scope = ("workspace-A", "project-A", "")
            first = json.loads((await europe.retrieve(query, cache_scope=scope)).body)
            repeat = json.loads((await europe.retrieve(query, cache_scope=scope)).body)
            self.assertEqual(repeat["retrieval"], {**first["retrieval"], "cache": "hit", "attempts": []})
            self.assertEqual(repeat["data"], first["data"])
            self.assertEqual(len(calls), 1)
            for other in (("workspace-B", "project-A", ""), ("workspace-A", "project-B", "")):
                result = json.loads((await europe.retrieve(query, cache_scope=other)).body)
                self.assertEqual(result["retrieval"]["cache"], "miss")
            key = (scope, query.query)
            europe.search_cache[key] = (time.monotonic() - 1, europe.search_cache[key][1])
            self.assertEqual(json.loads((await europe.retrieve(query, cache_scope=scope)).body)["retrieval"]["cache"], "miss")
            self.assertEqual(len(calls), 4)

    async def test_invalid_successful_response_is_not_cached(self):
        calls = []

        def fake(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={"resultList": {"result": None}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            europe = EuropePMC(client)
            for _ in range(2):
                await europe.retrieve(EuropeRequest(query="optical calibration"), cache_scope=("workspace-A", "project-A", ""))
            self.assertEqual(len(calls), 2)
            self.assertFalse(europe.search_cache)
