import asyncio
import re

import httpx

from .config import LOOPBACK, origin
from .core import APIError

SECRET = re.compile(r"sb_secret_[A-Za-z0-9_-]{16,}\Z")


class ScientificRest:
    """The server-only PostgREST interface used by scientific jobs and pgvector."""

    def __init__(self, value, key, client):
        self.base = origin(value, private_hosts=LOOPBACK, public_https=True)
        if not self.base or not SECRET.fullmatch(key):
            raise ValueError("Configure the scientific Supabase URL and server-only secret key.")
        self.key = key
        self.client = client

    @classmethod
    def from_settings(cls, settings, client):
        return cls(settings.values.get("SUPABASE_URL", ""), settings.values.get("SCIENTIFIC_SUPABASE_SECRET_KEY", ""), client)

    async def query(self, route, method="GET", params=None, data=None):
        if route not in {"zntx_scientific_jobs", "zntx_scientific_embeddings",
                         "rpc/zntx_save_scientific_embeddings", "rpc/zntx_rank_scientific_embeddings"}:
            raise ValueError("Unknown scientific storage route.")
        try:
            async with asyncio.timeout(8):
                response = await self.client.request(method, self.base + "/rest/v1/" + route, params=params, json=data,
                                                     headers={"apikey": self.key, "Prefer": "return=representation"},
                                                     follow_redirects=False)
                if response.is_success:
                    return response.json()
        except (TimeoutError, httpx.RequestError, ValueError) as exc:
            raise APIError(503, "Scientific job storage could not be reached. Retry shortly.") from exc
        if response.status_code == 404:
            raise APIError(503, "Apply the scientific migrations before using Supabase scientific storage.")
        raise APIError(503, "Scientific storage rejected the operation. Check the private storage settings.")
