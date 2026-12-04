"""Run only from the disposable Supabase integration harness."""

import os
import secrets
import unittest
from urllib.parse import urlsplit

import httpx

from backend.app.config import LOOPBACK, Settings
from backend.app.ranking import CloudVectors, SIZE
from backend.app.science_storage import ScientificRest


@unittest.skipUnless(os.environ.get("BACKEND_TEST_STAGING") == "1", "requires the disposable local Supabase test stack")
class CloudVectorIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_native_pgvector_cache_and_rank_are_scoped(self):
        settings = Settings.load(os.environ)
        url = urlsplit(settings.values.get("SUPABASE_URL", ""))
        self.assertTrue(url.scheme == "http" and url.hostname in LOOPBACK and url.port,
                        "Use only the disposable local Supabase stack")
        async with httpx.AsyncClient(trust_env=False) as client:
            vectors = CloudVectors(ScientificRest.from_settings(settings, client))
            scope = (secrets.token_hex(32), secrets.token_hex(32))
            signature = secrets.token_hex(32)
            one, two = secrets.token_hex(32), secrets.token_hex(32)
            first, second = [1.0, *([0.0] * (SIZE - 1))], [0.0, 1.0, *([0.0] * (SIZE - 2))]
            self.assertEqual(await vectors.read(scope, signature, [one, two]), {})
            await vectors.write(scope, signature, {one: first, two: second})
            self.assertEqual(await vectors.read(scope, signature, [two, one]), {one: first, two: second})
            self.assertEqual(await vectors.rank(scope, signature, [one, two], second), {one: 0.0, two: 1.0})
            foreign = (scope[0], secrets.token_hex(32))
            self.assertEqual(await vectors.read(foreign, signature, [one]), {})
            self.assertEqual(await vectors.rank(foreign, signature, [one], second), {})
