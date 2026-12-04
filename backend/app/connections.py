import asyncio
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from tempfile import NamedTemporaryFile

import httpx
from starlette.responses import JSONResponse

from .core import APIError, compact_json, request_json, sha256, utc_now, while_connected, workspace_token

PROVIDERS = {"serpapi", "zotero", "mendeley", "cloudflare"}
KEY = re.compile(r"[A-Za-z0-9_-]{20,200}\Z")
SERP_SOURCES = ["google", "scholar", "patents"]


class ConnectorVault:
    def __init__(self, directory):
        self.directory = directory
        self.database = directory / "connector-vault.db"
        self.key = directory / "connector-vault.key"
        self.lock = asyncio.Lock()
        self.cipher = None

    def open_key(self):
        # Publish a complete key atomically. Express can keep reading and writing the same vault.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not self.key.exists():
            with NamedTemporaryFile(dir=self.directory) as staged:
                staged.write(secrets.token_bytes(32))
                staged.flush()
                os.fsync(staged.fileno())
                try:
                    os.link(staged.name, self.key)
                except FileExistsError:
                    pass
        key = self.key.read_bytes()
        if len(key) != 32:
            raise APIError(500, "The connector vault key is invalid. Restore its secure backup.")
        self.key.chmod(0o600)
        with closing(sqlite3.connect(self.database, timeout=3)) as connection, connection:
            self.database.chmod(0o600)
            connection.execute("CREATE TABLE IF NOT EXISTS credentials (workspace_hash TEXT NOT NULL, provider TEXT NOT NULL, "
                               "payload BLOB NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(workspace_hash,provider))")
        return AESGCM(key)

    async def apply(self, token, provider, task, value=None):
        if provider not in PROVIDERS or not re.fullmatch(r"[a-f0-9]{64}", token or ""):
            raise ValueError("Invalid private connector scope.")
        digest = sha256(token)
        aad = f"{digest}:{provider}".encode()

        def operate():
            from cryptography.exceptions import InvalidTag

            with closing(sqlite3.connect(self.database, timeout=3)) as connection, connection:
                if task == "get":
                    item = connection.execute("SELECT payload FROM credentials WHERE workspace_hash=? AND provider=?", (digest, provider)).fetchone()
                    if not item:
                        return None
                    payload = item[0]
                    try:
                        return json.loads(self.cipher.decrypt(payload[:12], payload[28:] + payload[12:28], aad))
                    except (InvalidTag, ValueError) as exc:
                        raise APIError(500, "The private connector credentials could not be read. Restore the vault key or reconnect this account.") from exc
                if task == "delete":
                    connection.execute("DELETE FROM credentials WHERE workspace_hash=? AND provider=?", (digest, provider))
                    return None
                nonce = secrets.token_bytes(12)
                sealed = self.cipher.encrypt(nonce, compact_json(value), aad)
                # The existing Node envelope stores nonce, tag, then ciphertext.
                payload = nonce + sealed[-16:] + sealed[:-16]
                connection.execute("INSERT INTO credentials VALUES(?,?,?,?) ON CONFLICT(workspace_hash,provider) DO UPDATE SET "
                                   "payload=excluded.payload, updated_at=excluded.updated_at", (digest, provider, payload, utc_now()))

        async with self.lock:
            if self.cipher is None:
                self.cipher = await asyncio.to_thread(self.open_key)
            return await asyncio.to_thread(operate)


class Connections:
    def __init__(self, settings, client):
        self.vault = ConnectorVault(settings.root / ".data")
        self.client = client

    async def validate_serp(self, token, key):
        try:
            async with asyncio.timeout(12):
                async with self.client.stream("GET", "https://serpapi.com/account.json", params={"api_key": key},
                                              headers={"Accept": "application/json"}, follow_redirects=False) as response:
                    if not response.is_success:
                        return JSONResponse({"error": "SerpAPI could not validate this key. Check the key and account availability."},
                                            401 if response.status_code in {401, 403} else 502)
                    received = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(received) + len(chunk) > 64_000:
                            raise ValueError("Oversized account response")
                        received.extend(chunk)
                    account = json.loads(received)
                if not isinstance(account, dict) or account.get("error") or not isinstance(account.get("account_id"), str) or not account["account_id"]:
                    raise ValueError("Invalid account response")
                tested = utc_now()
                await self.vault.apply(token, "serpapi", "put", {"apiKey": key, "testedAt": tested})
                return JSONResponse({"connected": True, "provider": "SerpAPI", "testedAt": tested, "sources": SERP_SOURCES})
        except (TimeoutError, httpx.RequestError, APIError, ValueError, OSError, sqlite3.Error):
            return JSONResponse({"error": "The SerpAPI account check failed. Your existing connection was kept. Check the key or try again."}, 502)

    async def dispatch(self, request, route):
        method = "GET" if request.method == "HEAD" else request.method
        if (method, route) not in {("GET", "status"), ("POST", "serpapi"), ("DELETE", "serpapi")}:
            return None
        token = workspace_token(request)
        if method == "GET":
            info = await self.vault.apply(token, "serpapi", "get") or {}
            return JSONResponse({"serpapi": {"configured": bool(info.get("apiKey")), "provider": "SerpAPI", "testedAt": info.get("testedAt"),
                                            "sources": SERP_SOURCES}, "credentialStorage": "Encrypted on this server; excluded from workspace exports"})
        if method == "DELETE":
            await self.vault.apply(token, "serpapi", "delete")
            return JSONResponse({"disconnected": True})
        data = await request_json(request)
        key = data.get("apiKey") if isinstance(data, dict) else None
        if not isinstance(key, str) or not KEY.fullmatch(key.strip()):
            raise APIError(400, "Enter a valid SerpAPI key from your SerpAPI account.")
        return await while_connected(request, self.validate_serp(token, key.strip()))
