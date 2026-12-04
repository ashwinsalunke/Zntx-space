from http.cookiejar import DefaultCookiePolicy
from urllib.parse import quote

import anyio
import httpx
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from .core import APIError, request_bytes, while_connected

PRIVATE_HEADER = b"x-scrapetx-internal"
HOP_HEADERS = {
    b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization",
    b"te", b"trailer", b"transfer-encoding", b"upgrade", b"proxy-connection",
}


class RejectCookies(DefaultCookiePolicy):
    """Pass browser cookies through per request, without retaining them in the pool."""

    def set_ok(self, cookie, request):
        return False


def response_headers(headers):
    nominated = {part.strip().lower() for key, value in headers if key.lower() == b"connection" for part in value.split(b",")}
    return [(key.lower(), value) for key, value in headers if key.lower() not in HOP_HEADERS | nominated | {PRIVATE_HEADER}]


class CompatibilityAPI:
    def __init__(self, origin, token, client):
        self.origin = origin
        self.token = token
        self.client = client

    async def forward(self, request):
        if not self.origin:
            raise APIError(404, "API endpoint not found.")
        body = await request_bytes(request)
        raw_path = request.scope.get("raw_path") or quote(request.url.path, safe="/").encode("ascii")
        if raw_path.split(b"/", 2)[1:2] and not raw_path.startswith(b"//"):
            target = httpx.URL(self.origin).copy_with(raw_path=raw_path + (
                b"?" + request.scope["query_string"] if request.scope.get("query_string") else b""))
        else:
            raise APIError(400, "Invalid API path.")
        blocked = {b"host", b"content-length", b"forwarded", b"x-real-ip"}
        headers = [(key, value) for key, value in response_headers(request.scope["headers"])
                   if key not in blocked and not key.startswith(b"x-forwarded-")]
        headers.append((PRIVATE_HEADER, self.token.encode()))
        outbound = httpx.Request(request.method, target, headers=headers, content=body)
        try:
            upstream = await while_connected(request, self.client.send(outbound, stream=True, follow_redirects=False))
        except httpx.TimeoutException as exc:
            raise APIError(504, "The compatibility API timed out. Please retry.") from exc
        except httpx.RequestError as exc:
            raise APIError(503, "This service is temporarily unavailable. Please retry.") from exc

        async def stream():
            try:
                if upstream.is_stream_consumed:
                    yield upstream.content
                else:
                    async for chunk in upstream.aiter_raw():
                        yield chunk
            finally:
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()

        output = StreamingResponse(stream(), status_code=upstream.status_code, background=BackgroundTask(upstream.aclose))
        output.raw_headers = response_headers(upstream.headers.raw)
        return output
