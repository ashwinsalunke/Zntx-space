import asyncio
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.beta.data import purge
from backend.app.beta.gate import COOKIE
from backend.app.beta.store import BetaStore
from backend.app.config import Settings
from backend.app.core import APIError, sha256
from backend.app.main import create_app

APP = "https://beta.example.test"
OWNER = "11111111-0000-4000-8000-000000000000"
RESEARCHER = "22222222-0000-4000-8000-000000000000"
ADMIN = "coordinator@example.test"
MEMBER = "researcher@example.test"
AUTH_KEY = "sb_secret_fixture_only_for_auth_tests"
PUBLIC = "sb_publishable_fixture_only"
INTERNAL = "i" * 48


class Fixture:
    def __init__(self, root, *, exposed=False, signup=False):
        self.mail = {ADMIN: "invite"}
        self.paths = []
        self.writes = {}
        self.exposed, self.signup = exposed, signup
        self.compatibility = []
        self.gen_calls = 0
        self.outside_calls = 0
        self.mail_status = 200
        self.gemini_statuses = []
        self.purged_workspaces = []
        self.deleted_identities = []
        self.env = {
            "NODE_ENV": "production", "APP_ORIGIN": APP, "SCRAPETX_BETA_ENABLED": "1",
            "SCRAPETX_BETA_SECRET": "e" * 64, "SCRAPETX_BETA_ADMINS": ADMIN,
            "SUPABASE_URL": "https://database.example.test", "SUPABASE_PUBLISHABLE_KEY": PUBLIC,
            "SCIENTIFIC_SUPABASE_SECRET_KEY": AUTH_KEY, "SCIENTIFIC_STORAGE": "supabase",
            "SCRAPETX_PYTHON_AI": "1", "SCRAPETX_PYTHON_CONNECTIONS": "1", "SCRAPETX_PYTHON_MOLECULES": "1",
            "SCRAPETX_PYTHON_SCIENCE": "1",
            "SCRAPETX_PYTHON_DOCKING": "1", "SCRAPETX_LEGACY_URL": "http://legacy:5181",
            "SCRAPETX_INTERNAL_TOKEN": INTERNAL, "SCIENTIFIC_SERVICE_URL": "http://scientific-service:8787",
            "SCIENTIFIC_SERVICE_TOKEN": "s" * 48, "AI_PROVIDER": "google", "AI_MODEL": "fixture-generation",
            "AI_API_KEY": "synthetic-provider-key", "SCIENTIFIC_AI_INPUT_USD_PER_MTOK": "0.25",
            "SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK": "1.50",
        }
        self.settings = Settings.load(self.env, root)
        self.app = create_app(self.settings, service_transport=httpx.MockTransport(self.upstream),
                              compatibility_transport=httpx.MockTransport(self.legacy))

    def legacy(self, request):
        self.compatibility.append(request)
        if request.url.path == "/_private/scientific/ready":
            return httpx.Response(204)
        return httpx.Response(200, json={"ok": True})

    def upstream(self, request):
        path, mode, key = request.url.path, request.method, request.headers.get("apikey")
        self.paths.append((path, mode))
        if path == "/auth/v1/settings":
            return httpx.Response(200, json={"disable_signup": not self.signup})
        if path == "/auth/v1/invite":
            assert key == AUTH_KEY
            self.mail[json.loads(request.content)["email"]] = "invite"
            return httpx.Response(200, json={})
        if path == "/auth/v1/otp":
            body = json.loads(request.content)
            assert body["create_user"] is False
            self.mail[body["email"]] = "email"
            return httpx.Response(self.mail_status, json={})
        if path == "/auth/v1/verify":
            body = json.loads(request.content)
            email = body["email"]
            if self.mail.get(email) != body["type"] or body["token"] != "703152":
                return httpx.Response(403, json={})
            self.mail.pop(email)
            return httpx.Response(200, json={"access_token": "temporary-auth-fixture", "user": {
                "id": OWNER if email == ADMIN else RESEARCHER, "email": email, "email_confirmed_at": "fixture",
                "user_metadata": {"role": "admin"},
            }})
        if path == "/auth/v1/logout":
            return httpx.Response(204)
        if path.startswith("/auth/v1/admin/users/") and mode == "DELETE":
            assert key == AUTH_KEY
            self.deleted_identities.append(path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        if path.startswith("/rest/v1/"):
            if key == PUBLIC:
                return httpx.Response((200 if self.exposed else 403), json=[])
            assert key == AUTH_KEY
            if path == "/rest/v1/rpc/zntx_beta_purge_scopes":
                assert mode == "POST"
                self.purged_workspaces.extend(json.loads(request.content)["p_workspaces"])
                return httpx.Response(204)
            params = request.url.params
            if path == "/rest/v1/zntx_records":
                if mode == "POST":
                    row = json.loads(request.content)
                    assert not request.headers.get("x-workspace-token")
                    row["created_at"] = "2026-12-06T00:00:00Z"
                    self.writes[(row["workspace_hash"], row["id"])] = row
                    return httpx.Response(200, json=[row])
                rows = [value for (owner, identity), value in self.writes.items()
                        if params.get("workspace_hash") == "eq." + owner
                        and params.get("id") in (None, "eq." + identity)
                        and params.get("collection") in (None, "eq." + value["collection"])]
                return httpx.Response(200, json=rows if params.get("offset", "0") == "0" else [])
            return httpx.Response(200, json=[])
        if path == "/v1/health":
            return httpx.Response(200, json={"ok": True, "version": "1.2.0", "jats": True, "rdkit": True})
        if request.url.host == "generativelanguage.googleapis.com":
            self.gen_calls += 1
            if self.gemini_statuses:
                return httpx.Response(self.gemini_statuses.pop(0), json={})
            return httpx.Response(200, json={"usageMetadata": {
                "promptTokenCount": 1200, "candidatesTokenCount": 140, "thoughtsTokenCount": 20,
            }, "candidates": []})
        self.outside_calls += 1
        return httpx.Response(200, json={})


class PrivateBeta(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.fixture = Fixture(Path(self.scratch.name))
        self.client = TestClient(self.fixture.app, base_url=APP, headers={"Origin": APP})
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def sign_in(self, email=ADMIN):
        response = self.client.post("/api/beta/verify", json={"email": email, "code": "703152"})
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def test_cookie_guard_invites_logout_and_no_create_on_unknown_email(self):
        self.assertEqual(self.client.get("/api/config").status_code, 401)
        self.assertEqual(self.client.get("/api/beta/admin/status").status_code, 401)
        response = self.client.post("/api/beta/code", json={"email": "unknown@example.test"})
        self.assertEqual(response.json(), {"ok": True})
        self.assertNotIn(("/auth/v1/otp", "POST"), self.fixture.paths)
        self.assertEqual(self.client.post("/api/beta/verify", json={"email": MEMBER, "code": "703152"}).status_code, 401)
        response = self.sign_in()
        cookie = response.headers["set-cookie"].lower()
        for expected in ("__host-scrapetx-beta", "secure", "httponly", "samesite=strict", "path=/"):
            self.assertIn(expected, cookie)
        self.assertNotIn("temporary-auth-fixture", response.text)
        clone = self.client.cookies.get(COOKIE)
        self.assertEqual(self.client.post("/api/beta/logout", headers={"Origin": "https://elsewhere.example"}).status_code, 403)
        self.assertEqual(self.client.post("/api/beta/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/library", headers={"Cookie": COOKIE + "=" + clone}).status_code, 401)
        self.assertEqual(self.client.post("/api/beta/code", json={"email": ADMIN}).status_code, 200)
        self.sign_in()

    def test_researcher_isolation_practice_reset_and_staff_permissions(self):
        self.sign_in()
        admin_cookie = self.client.cookies.get(COOKIE)
        self.assertEqual(self.client.post("/api/beta/admin/invitations", json={"email": MEMBER}).status_code, 200)
        self.assertEqual(self.client.put("/api/records/notes/shared-id", json={"title": "Coordinator fixture"}).status_code, 200)
        self.client.cookies.clear()
        self.sign_in(MEMBER)
        self.assertEqual(self.client.get("/api/beta/session").json()["account"]["role"], "researcher")
        self.assertEqual(self.client.get("/api/beta/admin/status").status_code, 403)
        self.assertEqual(self.client.put("/api/beta/admin/limits", json={"geminiDaily": 999}).status_code, 403)
        query = "/api/records/notes/shared-id"
        self.assertEqual(self.client.get(query, headers={"X-Workspace-Token": "a" * 64}).status_code, 404)
        self.assertEqual(self.client.put(query, json={"title": "Researcher fixture"}).status_code, 200)
        practice = {"X-Scrapetx-Practice": "33333333-0000-4000-8000-000000000000"}
        self.assertEqual(self.client.get(query, headers=practice).status_code, 404)
        self.assertEqual(self.client.put(query, headers=practice, json={"title": "Practice fixture"}).status_code, 200)
        self.assertEqual(self.client.get(query).json()["title"], "Researcher fixture")
        self.client.get("/api/test-compatibility", headers={"X-Scrapetx-Workspace-Hash": "1" * 64, "Authorization": "synthetic"})
        forwarded = self.fixture.compatibility[-1]
        self.assertNotIn("cookie", forwarded.headers)
        self.assertNotIn("authorization", forwarded.headers)
        self.assertEqual(forwarded.headers["x-scrapetx-internal"], INTERNAL)
        self.assertEqual(self.client.get("/api/records/notes", headers={"Cookie": COOKIE + "=" + admin_cookie}).json()[0]["title"], "Coordinator fixture")
        self.assertEqual(self.client.patch("/api/beta/admin/accounts", json={"id": RESEARCHER, "status": "disabled"},
                                           headers={"Cookie": COOKIE + "=" + admin_cookie}).status_code, 200)
        self.assertEqual(self.client.get(query).status_code, 401)

    def test_export_and_deletion_approval_are_account_scoped(self):
        self.sign_in()
        self.client.put("/api/records/notes/synthetic", json={"title": "Public fixture"})
        result = self.client.get("/api/beta/account/export")
        self.assertEqual(result.status_code, 200, result.text[:200] if result.status_code != 200 else "")
        with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
            self.assertEqual(json.loads(archive.read("account.json"))["email"], ADMIN)
            self.assertTrue(any("Public fixture" in archive.read(name).decode() for name in archive.namelist() if name.endswith(".json")))
        self.assertEqual(self.client.request("DELETE", "/api/beta/account", json={"confirm": MEMBER}).status_code, 400)
        beta = self.fixture.app.state.beta
        with self.assertRaises(APIError):
            self.client.portal.call(purge, beta, OWNER)
        self.assertEqual(self.fixture.purged_workspaces, [])
        self.assertEqual(self.client.request("DELETE", "/api/beta/account", json={"confirm": ADMIN}).status_code, 202)
        self.assertEqual(self.client.get("/api/config").status_code, 401)
        owners = self.client.portal.call(beta.store.scopes, OWNER)
        self.client.portal.call(purge, beta, OWNER)
        self.assertEqual(self.fixture.purged_workspaces, [row["owner"] for row in owners])
        self.assertEqual(self.fixture.deleted_identities, [OWNER])
        self.assertEqual(self.client.portal.call(beta.store.scopes, OWNER), [])

    def test_revoked_invitation_cannot_open_an_account(self):
        self.sign_in()
        request = {"email": MEMBER}
        self.assertEqual(self.client.post("/api/beta/admin/invitations", json=request).status_code, 200)
        self.assertEqual(self.client.request("DELETE", "/api/beta/admin/invitations", json=request).status_code, 200)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/beta/verify", json={**request, "code": "703152"}).status_code, 401)
        self.assertIn(MEMBER, self.fixture.mail)

    def test_code_endpoint_does_not_show_provider_failure_or_roster_membership(self):
        self.sign_in()
        self.fixture.mail_status = 503
        enrolled = self.client.post("/api/beta/code", json={"email": ADMIN})
        unknown = self.client.post("/api/beta/code", json={"email": "unknown@example.test"})
        self.assertEqual((enrolled.status_code, enrolled.json()), (200, {"ok": True}))
        self.assertEqual((unknown.status_code, unknown.json()), (enrolled.status_code, enrolled.json()))
        self.assertEqual(self.fixture.paths.count(("/auth/v1/otp", "POST")), 1)

    def test_operations_requires_private_service_identity_and_returns_totals_only(self):
        self.sign_in()
        endpoint = "/internal/v1/beta/operations"
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        result = self.client.get(endpoint, headers={"Authorization": "Bearer " + INTERNAL})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(set(result.json()["queues"]), {"scientific", "research_sessions", "docking"})
        self.assertNotIn(ADMIN, result.text)
        self.assertNotIn(OWNER, result.text)

    def test_capacity_retry_stops_at_the_request_budget(self):
        self.sign_in()
        self.assertEqual(self.client.put("/api/beta/admin/limits", json={"geminiDaily": 2}).status_code, 200)
        self.client.get("/api/config")
        owner = self.client.portal.call(self.fixture.app.state.beta.store.scopes, OWNER)[0]["owner"]
        headers = {"Authorization": "Bearer " + INTERNAL, "X-Scrapetx-Workspace-Hash": owner}
        packet = {"operation": "capacity", "payload": {
            "systemInstruction": {"parts": [{"text": "Summarize a public fixture."}]},
            "contents": [{"role": "user", "parts": [{"text": "Synthetic public source."}]}],
            "generationConfig": {"candidateCount": 1, "maxOutputTokens": 1024},
        }}
        self.fixture.gemini_statuses = [503]
        result = self.client.post("/internal/v1/ai", json=packet, headers=headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["X-Scrapetx-Attempts"], "2")
        blocked = self.client.post("/internal/v1/ai", json=packet, headers=headers)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(self.fixture.gen_calls, 2)
        counts = self.client.get("/api/beta/usage").json()
        self.assertEqual(counts["counts"]["geminiDaily"], 2)
        self.assertGreater(counts["counts"]["geminiTokensDaily"], 1360)
        self.assertEqual(counts["gemini"]["tokenReceipts"], 1)

    def test_upload_docking_research_and_model_enforcement_at_ingress_and_provider(self):
        self.sign_in()
        self.assertEqual(self.client.put("/api/beta/admin/limits", json={
            "researchDaily": 0, "dockingDaily": 0, "fileBytes": 3, "geminiDaily": 1, "externalDaily": 0,
        }).status_code, 200)
        self.assertEqual(self.client.post("/api/research-sessions/project", json={}).status_code, 429)
        self.assertEqual(self.client.post("/api/docking/jobs", json={}).status_code, 429)
        self.assertEqual(self.client.post("/api/scientific/documents", json={"files": [{"name":"data.csv","data":"MTIzNA=="}]}).status_code, 413)
        self.assertEqual(self.client.get("/api/library").status_code, 200)
        owner = asyncio.run(self.fixture.app.state.beta.store.scopes(OWNER))[0]["owner"]
        headers = {"Authorization": "Bearer " + INTERNAL, "X-Scrapetx-Workspace-Hash": owner}
        packet = {"operation": "generate","payload": {
            "systemInstruction": {"parts": [{"text": "Summarize public records."}]},
            "contents": [{"role": "user", "parts": [{"text": "Synthetic public source."}]}],
            "generationConfig": {"candidateCount": 1, "maxOutputTokens": 3500,
                "responseMimeType": "application/json", "responseJsonSchema": {"type": "object"}},
        }}
        self.assertEqual(self.client.post("/internal/v1/ai", json=packet).status_code, 401)
        self.assertEqual(self.client.post("/internal/v1/ai", json=packet, headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/internal/v1/ai", json=packet, headers=headers).status_code, 429)
        self.assertEqual(self.client.post("/internal/v1/beta/external", headers=headers).status_code, 429)
        self.assertEqual(self.fixture.gen_calls, 1)
        usage = self.client.get("/api/beta/usage").json()
        self.assertEqual(usage["counts"]["geminiDaily"], 1)
        self.assertEqual(usage["counts"]["geminiTokensDaily"], 1360)
        self.assertEqual(usage["gemini"]["inputTokens"], 1200)
        self.assertEqual(usage["gemini"]["outputTokens"], 140)
        self.assertAlmostEqual(usage["gemini"]["estimatedUsd"], .00054)
        cumulative = self.client.get("/api/beta/admin/status").json()["usage"]
        self.assertEqual(cumulative["counts"]["geminiDaily"], 1)
        self.assertEqual(cumulative["gemini"], usage["gemini"])

    def test_fails_closed_if_direct_database_access_or_signup_is_enabled(self):
        for scenario in ("exposed", "signup"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as scratch:
                fixture = Fixture(Path(scratch), **{scenario: True})
                with TestClient(fixture.app, base_url=APP, headers={"Origin": APP}) as client:
                    self.assertEqual(client.get("/readyz").status_code, 503)
                    self.assertEqual(client.post("/api/beta/verify", json={"email": ADMIN, "code": "703152"}).status_code, 503)


class Controls(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_token_gate_and_idempotent_provider_receipts(self):
        with tempfile.TemporaryDirectory() as scratch:
            store = BetaStore(Path(scratch) / "control.sqlite", "4" * 64, {ADMIN}, {
                "geminiTokensDaily": 300, "globalGeminiTokensDaily": 300,
            })
            await store.start()
            await store.session(OWNER, ADMIN, "invite")
            await store.invite(OWNER, MEMBER)
            await store.session(RESEARCHER, MEMBER, "invite")
            incoming = [OWNER, RESEARCHER] * 4
            attempts = await asyncio.gather(*(store.reserve_model(owner, 140) for owner in incoming), return_exceptions=True)
            admitted = [(owner, result) for owner, result in zip(incoming, attempts) if isinstance(result, str)]
            self.assertEqual(len(admitted), 2)
            self.assertTrue(all(isinstance(value, str) or isinstance(value, APIError) and value.status == 429 for value in attempts))
            self.assertEqual((await store.usage())["counts"], {"geminiDaily": 2, "geminiTokensDaily": 280})
            account, token = admitted[0]
            receipt = {"kind": "generation", "inputTokens": 10, "outputTokens": 10, "reasoningTokens": 1,
                       "totalTokens": 25, "estimatedUsd": 0.00005}
            await asyncio.gather(*(store.record_model(account, token, receipt) for _ in range(3)))
            usage = await store.usage()
            self.assertEqual(usage["counts"]["geminiTokensDaily"], 165)
            self.assertEqual(usage["gemini"]["tokenReceipts"], 1)
            self.assertAlmostEqual(usage["gemini"]["estimatedUsd"], .00005)
            await store.reserve_model(OWNER, 130)
            with self.assertRaises(APIError):
                await store.reserve_model(RESEARCHER, 10)

    async def test_expiring_invitations_and_restored_session_revocation(self):
        with tempfile.TemporaryDirectory() as scratch:
            clock = [7_200_000]
            store = BetaStore(Path(scratch) / "control.sqlite", "4" * 64, {ADMIN}, clock=lambda: clock[0])
            await store.start()
            await store.session(OWNER, ADMIN, "invite")
            await store.invite(OWNER, MEMBER)
            self.assertTrue(await store.approved(MEMBER, "invite"))
            clock[0] += 86_400
            self.assertFalse(await store.approved(MEMBER, "invite"))
            with self.assertRaises(APIError):
                await store.session(RESEARCHER, MEMBER, "invite")
            scope = await store.scope(OWNER)
            token = await store.session(OWNER, ADMIN, "email")
            await store.clear_sessions()
            self.assertIsNone(await store.authenticate(sha256(token)))
            self.assertEqual(await store.scope(OWNER), scope)

    async def test_updated_operator_allowlist_changes_roles_and_revokes_sessions(self):
        with tempfile.TemporaryDirectory() as scratch:
            control = Path(scratch) / "control.sqlite"
            store = BetaStore(control, "4" * 64, {ADMIN})
            await store.start()
            admin_session = await store.session(OWNER, ADMIN, "invite")
            await store.invite(OWNER, MEMBER)
            member_session = await store.session(RESEARCHER, MEMBER, "invite")

            restarted = BetaStore(control, "4" * 64, {MEMBER})
            await restarted.start()
            await restarted.reconcile_roles()
            self.assertIsNone(await restarted.authenticate(sha256(admin_session)))
            self.assertIsNone(await restarted.authenticate(sha256(member_session)))
            for account, email, expected in ((OWNER, ADMIN, "researcher"), (RESEARCHER, MEMBER, "admin")):
                token = await restarted.session(account, email, "email")
                self.assertEqual((await restarted.authenticate(sha256(token)))["role"], expected)

    async def test_session_expiry_validation_and_atomic_limits(self):
        with tempfile.TemporaryDirectory() as scratch:
            clock = [7_200_000]
            store = BetaStore(Path(scratch) / "control.sqlite", "4" * 64, {ADMIN},
                              {"geminiDaily": 2, "globalGeminiDaily": 2, "storageBytes": 20},
                              clock=lambda: clock[0], idle=60, lifetime=120)
            await store.start()
            session = await store.session(OWNER, ADMIN, "invite")
            self.assertTrue(await store.authenticate(sha256(session)))
            attempts = await asyncio.gather(*(store.charge(OWNER, {"geminiDaily": 1}) for _ in range(6)), return_exceptions=True)
            self.assertEqual(sum(value is None for value in attempts), 2)
            self.assertTrue(all(value is None or isinstance(value, APIError) and value.status == 429 for value in attempts))
            await store.charge(OWNER, {"storageBytes": 12})
            with self.assertRaises(APIError):
                await store.charge(OWNER, {"storageBytes": 9})
            clock[0] += 61
            self.assertIsNone(await store.authenticate(sha256(session)))
            a, a_hash = await store.scope(OWNER)
            b, b_hash = await store.scope(OWNER, "33333333-0000-4000-8000-000000000000")
            self.assertNotEqual(a_hash, b_hash)
            self.assertEqual(await store.account_for(b_hash), OWNER)
            self.assertNotEqual(a, b)
