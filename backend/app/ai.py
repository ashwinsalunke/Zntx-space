import asyncio
import base64
import binascii
import hmac
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.responses import Response

from .config import LOOPBACK
from .core import APIError, compact_json, js_length, request_json, sha256, utc_now, while_connected

MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}\Z")
COMPATIBLE_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}\Z")
GOOGLE = "https://generativelanguage.googleapis.com/v1beta/models/"
RESPONSE_BYTES = 1024 * 1024
TOKENIZATION_MARGIN = 4096
THINKING_RESERVE = 65_536
LOGGER = logging.getLogger("scrapetx.ai")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def plain(text):
    return CONTROL.sub("", text).strip()


def provider_request(config, system, user, schema=None, *, images=(), max_tokens=8192):
    if config.adapter == "google":
        generation = {"candidateCount": 1, "maxOutputTokens": max_tokens}
        if schema:
            generation.update(responseMimeType="application/json", responseJsonSchema=schema)
        return {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}, *images]}], "generationConfig": generation}
    return {"model": config.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False, **({"response_format": {"type": "json_object"}} if schema else {})}


def provider_payload(response):
    failure = response.headers.get("x-scrapetx-failure")
    if failure == "timeout":
        raise APIError(504, "ScrapeTx AI timed out. Try a shorter request or retry later.", "AI_TIMEOUT")
    if failure == "unavailable":
        raise APIError(502, "ScrapeTx AI cannot connect. Check the private server configuration and upstream availability.", "AI_PROVIDER_UNAVAILABLE")
    if failure in {"oversized", "invalid"}:
        text = ("ScrapeTx AI received a response that exceeded the allowed size." if failure == "oversized"
                else "ScrapeTx AI received an invalid response. Please try again.")
        raise APIError(502, text, "INVALID_AI_OUTPUT")
    status = response.status_code
    if 200 <= status < 300:
        return json.loads(response.body)
    if status == 503:
        raise APIError(503, "ScrapeTx AI is temporarily unavailable because its upstream service is at capacity. Please try again shortly.", "AI_CAPACITY_UNAVAILABLE")
    message = {401: "ScrapeTx AI could not authenticate. Check the private server credentials.",
               403: "ScrapeTx AI could not authenticate. Check the private server credentials.",
               429: "ScrapeTx AI's upstream rate limit or quota was reached. Please retry later or check the provider account."}
    raise APIError(429 if status == 429 else 502, message.get(status,
        "ScrapeTx AI could not complete the request. Please retry or check the private server configuration."), "AI_PROVIDER_ERROR")


def provider_text(config, data):
    data = data if isinstance(data, dict) else {}
    google = config.adapter == "google"
    choices = data.get("candidates" if google else "choices")
    chosen = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    finish = chosen.get("finishReason" if google else "finish_reason")
    if finish == ("MAX_TOKENS" if google else "length"):
        raise APIError(502, "ScrapeTx AI's response was cut off. Try a shorter request or fewer papers.", "AI_OUTPUT_TRUNCATED")
    if google:
        feedback = data.get("promptFeedback")
        if (isinstance(feedback, dict) and feedback.get("blockReason")) or finish and finish != "STOP":
            raise APIError(502, "ScrapeTx AI could not answer this request. Try rephrasing it or supplying different evidence.", "AI_CONTENT_BLOCKED")
        parts = (chosen.get("content") or {}).get("parts") if isinstance(chosen.get("content"), dict) else []
        content = "\n".join(part["text"] for part in parts if isinstance(part, dict) and not part.get("thought")
                            and isinstance(part.get("text"), str)) if isinstance(parts, list) else ""
    else:
        message = chosen.get("message")
        content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip() or js_length(content) > 80000:
        raise APIError(502, "ScrapeTx AI received an empty or invalid response.", "INVALID_AI_OUTPUT")
    return plain(content.replace(config.api_key, "[redacted]") if config.api_key else content)


@dataclass(frozen=True)
class AIConfig:
    adapter: str
    model: str
    alternate: str
    embedding: str
    endpoint: str
    api_key: str = field(repr=False)
    configured: bool = False
    error: str | None = None
    missing: tuple[str, ...] = ()

    @classmethod
    def load(cls, env):
        adapter = env.get("AI_PROVIDER", "").strip().lower() or "openai-compatible"
        model = env.get("AI_MODEL", "").strip()
        alternate = env.get("AI_FALLBACK_MODEL", "").strip().removeprefix("models/")
        embedding = (env.get("SCIENTIFIC_EMBEDDING_MODEL") or "gemini-embedding-001").strip().removeprefix("models/")
        secret = env.get("AI_API_KEY", "").strip()
        if adapter == "google":
            model = model.removeprefix("models/")
            error = "The private AI deployment identifier is invalid. Check the server configuration." if model and not MODEL.fullmatch(model) else None
            if alternate and (not MODEL.fullmatch(alternate) or alternate == model):
                error = "The private alternate AI connection is invalid. Use a different valid deployment identifier in the server configuration."
            missing = tuple(key for key, value in (("AI_MODEL", model), ("AI_API_KEY", secret)) if not value)
            return cls(adapter, model, alternate, embedding, GOOGLE + model + ":generateContent", secret, not error and not missing, error, missing)
        local, endpoint, error = False, "", None
        try:
            raw = env.get("AI_BASE_URL", "").strip()
            value = urlsplit(raw or "https://api.openai.com/v1")
            local = value.hostname in LOOPBACK and bool(raw)
            if not (value.hostname and value.username is None and value.password is None and not value.query and not value.fragment
                    and not re.search(r"[\s\\]", value.hostname) and value.port != 0
                    and (value.scheme == "https" or value.scheme == "http" and local)):
                raise ValueError
            endpoint = value.geturl().rstrip("/") + "/chat/completions"
        except ValueError:
            error = ("AI_BASE_URL must be an HTTPS API base URL without credentials, query, or fragment. "
                     "HTTP is allowed only for explicitly configured localhost, 127.0.0.1, or ::1.")
        if adapter not in {"openai", "openai-compatible"}:
            error = "The private AI adapter setting is invalid. Check the server configuration."
            local = False
        if model and not COMPATIBLE_MODEL.fullmatch(model):
            error = "AI_MODEL must be a valid model identifier of at most 120 characters."
        if alternate:
            error = "The private alternate AI connection is not supported by the selected adapter."
        missing = tuple(key for key, value in (("AI_MODEL", model), ("AI_API_KEY", local or secret)) if not value)
        return cls(adapter, model, "", "", endpoint, secret, not error and not missing, error, missing)

    @property
    def can_embed(self):
        return bool(self.configured and self.adapter == "google" and MODEL.fullmatch(self.embedding))

    @property
    def embedding_signature(self):
        return sha256("science-embeddings-v1:" + self.embedding)


class ProviderPacket(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["generate", "capacity", "alternate", "embedding"]
    payload: dict


def fitted_text(value, maximum=210_000):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def valid_image(part):
    if not isinstance(part, dict):
        return None
    image = part.get("inlineData")
    if not isinstance(image, dict) or set(image) != {"mimeType", "data"}:
        return None
    data = image["data"]
    if not isinstance(data, str) or len(data) > 614_400:
        return None
    try:
        payload = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        return None
    signatures = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",)}
    media_type = image["mimeType"]
    matches = isinstance(media_type, str) and payload.startswith(signatures.get(media_type, ()))
    if media_type == "image/webp":
        matches = payload.startswith(b"RIFF") and payload[8:12] == b"WEBP"
    return len(payload) if matches and 0 < len(payload) <= 450 * 1024 else None


def validate_google(payload):
    if set(payload) != {"systemInstruction", "contents", "generationConfig"}:
        return False
    system = payload["systemInstruction"]
    contents = payload["contents"]
    generation = payload["generationConfig"]
    if not (isinstance(system, dict) and isinstance(system.get("parts"), list) and len(system["parts"]) == 1
            and isinstance(system["parts"][0], dict) and fitted_text(system["parts"][0].get("text"))
            and isinstance(contents, list) and len(contents) == 1 and isinstance(contents[0], dict)
            and contents[0].get("role") == "user" and isinstance(generation, dict)
            and generation.get("candidateCount") == 1 and type(generation.get("maxOutputTokens")) is int
            and 1 <= generation["maxOutputTokens"] <= 8192
            and set(generation) <= {"candidateCount", "maxOutputTokens", "responseMimeType", "responseJsonSchema"}):
        return False
    parts = contents[0].get("parts")
    if not isinstance(parts, list) or len(parts) not in {1, 3, 5}:
        return False
    total = 0
    for i, part in enumerate(parts):
        if i % 2 or i == 0:
            if not isinstance(part, dict) or set(part) != {"text"} or not fitted_text(part["text"]):
                return False
        else:
            size = valid_image(part)
            if not size:
                return False
            total += size
    return total <= 675_000


def validate_embedding(payload, model):
    items = payload.get("requests")
    if not isinstance(items, list) or not 1 <= len(items) <= 33 or set(payload) != {"requests"}:
        return False
    for item in items:
        if not (isinstance(item, dict) and set(item) == {"model", "content", "taskType", "outputDimensionality"}
                and item["model"] == "models/" + model and item["taskType"] in ("RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT")
                and type(item["outputDimensionality"]) is int and item["outputDimensionality"] == 768):
            return False
        parts = item["content"].get("parts") if isinstance(item["content"], dict) else None
        if not (isinstance(parts, list) and len(parts) == 1 and isinstance(parts[0], dict)
                and set(parts[0]) == {"text"} and fitted_text(parts[0]["text"], 3200)):
            return False
    return True


def validate_compatible(payload, model):
    messages = payload.get("messages")
    return (set(payload) <= {"model", "messages", "stream", "response_format"} and payload.get("model") == model
            and payload.get("stream") is False and isinstance(messages, list) and len(messages) == 2
            and all(isinstance(item, dict) and set(item) == {"role", "content"} and item["role"] == role
                    and fitted_text(item["content"]) for item, role in zip(messages, ("system", "user"), strict=True))
            and ("response_format" not in payload or payload["response_format"] == {"type": "json_object"}))


def usage_estimate(kind, env, payload=None, input_bytes=None, success=True):
    metadata = (payload or {}).get("usageMetadata", {})
    metadata = metadata if isinstance(metadata, dict) else {}

    def count(key):
        value = metadata.get(key)
        return value if type(value) is int and 0 <= value <= 9_007_199_254_740_991 else None

    def rate(key):
        try:
            value = float(env.get(key, ""))
            return value if 0 <= value <= 10_000 else None
        except ValueError:
            return None

    embedding = kind == "embedding"
    incoming, outgoing, thinking = (count(key) for key in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount"))
    approx = (input_bytes + 3) // 4 if incoming is None and input_bytes else None
    rate_in = rate("SCIENTIFIC_EMBEDDING_USD_PER_MTOK" if embedding else "SCIENTIFIC_AI_INPUT_USD_PER_MTOK")
    rate_out = 0 if embedding else rate("SCIENTIFIC_AI_OUTPUT_USD_PER_MTOK")
    bill_in = incoming if incoming is not None else approx
    bill_out = 0 if embedding else None if outgoing is None else outgoing + (thinking or 0)
    estimated = (float(f"{(bill_in * rate_in + bill_out * rate_out) / 1_000_000:.8g}")
                 if success and None not in (bill_in, bill_out, rate_in, rate_out) else None)
    return {"provider": "ScrapeTx AI", "kind": kind, "outcome": "received" if success else "unavailable", "at": utc_now(),
            "inputTokens": incoming, "outputTokens": outgoing, "reasoningTokens": thinking, "totalTokens": count("totalTokenCount"),
            "inputTokenEstimate": approx, "estimatedUsd": estimated, "observedBillingUsd": None}


class AIProvider:
    def __init__(self, env, client, retry_delay=.6, *, beta=None):
        self.config = AIConfig.load(env)
        self.env = env
        self.client = client
        self.slots = asyncio.Semaphore(5)
        self.retry_delay = retry_delay
        self.beta = beta

    async def call(self, operation, payload):
        config = self.config
        if not config.configured:
            return Response(status_code=503, headers={"X-Scrapetx-Failure": "unconfigured"})
        native = config.adapter == "google"
        endpoint = config.endpoint
        allowed = validate_google(payload) if native else validate_compatible(payload, config.model)
        if operation == "embedding":
            allowed = config.can_embed and validate_embedding(payload, config.embedding)
            endpoint = GOOGLE + config.embedding + ":batchEmbedContents"
        if operation == "alternate":
            allowed = allowed and native and bool(config.alternate)
            endpoint = GOOGLE + config.alternate + ":generateContent"
        if not allowed:
            raise APIError(400, "Invalid private AI request.")
        if self.slots.locked():
            return Response(status_code=429)
        body = compact_json(payload)
        token_reserve = (len(body) + TOKENIZATION_MARGIN + THINKING_RESERVE + payload["generationConfig"]["maxOutputTokens"]
                         if self.beta and operation != "embedding" else len(body) + TOKENIZATION_MARGIN)
        timeout = 18 if operation == "embedding" else 50
        async with self.slots:
            try:
                async with asyncio.timeout(timeout):
                    status, data, error = await self.send(endpoint, body, native, token_reserve)
                    attempts, used_alternate = 1, operation == "alternate"
                    if operation == "capacity" and status == 503:
                        await asyncio.sleep(self.retry_delay)
                        status, data, error = await self.send(endpoint, body, native, token_reserve)
                        attempts += 1
                        if status == 503 and native and config.alternate:
                            status, data, error = await self.send(GOOGLE + config.alternate + ":generateContent", body, native, token_reserve)
                            attempts += 1
                            used_alternate = True
            except (httpx.TimeoutException, TimeoutError):
                LOGGER.info('{"event":"provider_timeout","family":"gemini"}')
                return Response(status_code=504, headers={"X-Scrapetx-Failure": "timeout"})
            except httpx.RequestError:
                LOGGER.info('{"event":"provider_unavailable","family":"gemini"}')
                return Response(status_code=502, headers={"X-Scrapetx-Failure": "unavailable"})
        result = {"Cache-Control": "no-store", "X-Scrapetx-Attempts": str(attempts),
                  "X-Scrapetx-Alternate": "1" if used_alternate else "0"}
        if error:
            result["X-Scrapetx-Failure"] = error
        return Response(data, status, result, media_type="application/json")

    async def send(self, endpoint, body, native, token_reserve):
        began = time.monotonic()
        account, attempt = None, None
        if self.beta:
            account = await self.beta.require_owner()
            # Use a conservative allowance without sending the source to a second API.
            attempt = await self.beta.store.reserve_model(account, token_reserve)
        config = self.config
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if config.api_key:
            headers["X-goog-api-key" if native else "Authorization"] = config.api_key if native else "Bearer " + config.api_key
        provider_timeout = httpx.Timeout(50, connect=4, pool=3)
        async with self.client.stream("POST", endpoint, content=body, headers=headers, follow_redirects=False, timeout=provider_timeout) as wire:
            if not wire.is_success:
                LOGGER.info('{"event":"provider_rejected","family":"gemini","status":%d}', wire.status_code)
                return (502, b"", "unavailable") if 300 <= wire.status_code < 400 else (wire.status_code, b"", "")
            size = wire.headers.get("content-length", "")
            if size.isdecimal() and (len(size) > 10 or int(size) > RESPONSE_BYTES):
                return 502, b"", "oversized"
            result = bytearray()
            async for chunk in wire.aiter_bytes():
                if len(result) + len(chunk) > RESPONSE_BYTES:
                    return 502, b"", "oversized"
                result.extend(chunk)
            try:
                parsed = json.loads(result)
            except (ValueError, RecursionError):
                return 502, b"", "invalid"
            usage = usage_estimate("embedding" if endpoint.endswith(":batchEmbedContents") else "generation", self.env,
                                   parsed if isinstance(parsed, dict) else None)
            if account:
                await self.beta.store.record_model(account, attempt, usage)
            LOGGER.info("provider_complete status=%d ms=%.1f input_tokens=%s output_tokens=%s", wire.status_code,
                        (time.monotonic() - began) * 1000, usage["inputTokens"], usage["outputTokens"])
            return wire.status_code, bytes(result), ""


def private_credential(request, key):
    supplied = request.headers.getlist("authorization")
    if not key or len(supplied) != 1 or not hmac.compare_digest(supplied[0].encode("utf-8"), ("Bearer " + key).encode("ascii")):
        raise APIError(401, "Private backend authentication required.")


async def provider_api(request: Request, key):
    private_credential(request, key)
    try:
        body = ProviderPacket.model_validate(await request_json(request, 1_440_000))
    except ValidationError as exc:
        raise APIError(400, "Invalid private AI request.") from exc
    return await while_connected(request, request.app.state.ai.call(body.operation, body.payload))
