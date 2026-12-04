import asyncio
import json
import math
import re
import sqlite3
import time
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import quote, unquote, urlencode, urlsplit

import httpx
from starlette.responses import JSONResponse

from .ai_tasks import evidence_url
from .core import APIError, js_length, sha256, utc_now, workspace_token

SOURCES = {
    "google": ("Google Search", "google", "https://www.google.com/search", "https://serpapi.com/search-api"),
    "scholar": ("Google Scholar", "google_scholar", "https://scholar.google.com/scholar", "https://serpapi.com/google-scholar-api"),
    "patents": ("Google Patents", "google_patents", "https://patents.google.com/", "https://serpapi.com/google-patents-api"),
}
WARNINGS = [
    "Retrieved through SerpAPI, a third-party search provider; this is not an official Google API connection.",
    "Descriptions are search snippets, not full abstracts or complete documents. Open each original source to verify its content.",
    "Search result totals are estimates supplied by the provider. Only the first page (up to 20 records) is returned.",
]


class SearchFailure(APIError):
    def __init__(self, status, code, message, retry=None):
        super().__init__(status, message, code)
        self.retry = retry


def child(data, name):
    result = data.get(name) if isinstance(data, dict) else None
    return result if isinstance(result, dict) else {}


def plain(value, max_length):
    if type(value) not in {int, float, str}:
        return ""
    value = re.sub(r"<script\b[^>]*>[\s\S]*?</script\s*>", "", str(value), flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>|[\x00-\x1f\x7f]", " ", value)).strip()[:max_length]


def numeric(value, default=None):
    if type(value) not in {int, float, str} or not str(value).strip():
        return default
    try:
        number = float(str(value).replace(",", ""))
    except ValueError:
        return default
    return int(number) if math.isfinite(number) and 0 <= number <= 9_007_199_254_740_991 and number.is_integer() else default


def source_year(value):
    match = re.search(r"\b((?:1[5-9]|20)[0-9]{2})\b", str(value or ""))
    return int(match[1]) if match else None


def exact_date(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) else ""


def original_link(value):
    if not isinstance(value, str) or js_length(value) > 2048 or re.search(r"[\x00-\x20\x7f]", value):
        return ""
    link = evidence_url(value)
    host = urlsplit(link).hostname or ""
    return "" if host == "serpapi.com" or host.endswith(".serpapi.com") else link


def cited_doi(value):
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", plain(value, 512), flags=re.I)
    return doi if re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi, re.I) else ""


def normalize(source, data):
    rows = data.get("organic_results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        if not isinstance(data, dict) or "organic_results" in data or child(data, "search_metadata").get("status") != "Success":
            raise SearchFailure(502, "SOURCE_INVALID_RESPONSE", "SerpAPI returned an unreadable search result.")
        rows = []
    results, seen = [], set()
    for row in rows[:20]:
        if not isinstance(row, dict) or (source == "patents" and row.get("is_scholar")):
            continue
        title, url = plain(row.get("title"), 1200), original_link(row.get("patent_link" if source == "patents" else "link"))
        if not title or not url or url in seen:
            continue
        seen.add(url)
        snippet = plain(row.get("snippet"), 6000)
        publication = child(row, "publication_info")
        summary = plain(publication.get("summary"), 2000)
        date = exact_date(row.get("publication_date"))
        inventor = plain(row.get("inventor"), 1000)
        names = publication.get("authors") if isinstance(publication.get("authors"), list) else []
        authors = [name for item in names[:60] if isinstance(item, dict) and (name := plain(item.get("name"), 250))] if source == "scholar" else (
            [inventor] if source == "patents" and inventor else [])
        year = date if source == "patents" else (publication.get("year") or summary) if source == "scholar" else row.get("date")
        result = {"id": f"serpapi-{source}-{sha256(url)[:24]}", "title": title, "url": url, "authors": authors, "year": source_year(year),
                  "abstract": "", "snippet": snippet, "description": snippet, "contentType": "search-snippet", "source": SOURCES[source][0],
                  "provider": "SerpAPI", "type": {"patents": "patent", "scholar": "scholarly-result"}.get(source, "webpage"),
                  "citations": numeric(child(child(row, "inline_links"), "cited_by").get("total")) if source == "scholar" else None,
                  "openAccess": False}
        if source == "scholar":
            result["publicationInfo"] = summary
            uri = urlsplit(url)
            doi = cited_doi(row.get("doi")) or (cited_doi(unquote(uri.path[1:])) if uri.hostname in {"doi.org", "dx.doi.org"} else "")
            if doi:
                result["doi"] = doi
            links = row.get("resources") if isinstance(row.get("resources"), list) else []
            pdf = next((href for link in links if isinstance(link, dict) and link.get("file_format") == "PDF"
                        and (href := original_link(link.get("link")))), "")
            if pdf:
                result["pdf"] = pdf
        elif source == "patents":
            result.update(publicationNumber=plain(row.get("publication_number"), 100), inventor=inventor,
                          assignee=plain(row.get("assignee"), 1000), publicationDate=date,
                          priorityDate=exact_date(row.get("priority_date")), filingDate=exact_date(row.get("filing_date")),
                          grantDate=exact_date(row.get("grant_date")))
            if pdf := original_link(row.get("pdf")):
                result["pdf"] = pdf
        else:
            result["searchDateLabel"] = plain(row.get("date"), 100)
        results.append(result)
    return {"results": results, "total": numeric(child(data, "search_information").get("total_results"), len(results))}


def arguments(query):
    if set(query) - {"source", "q", "yearFrom", "yearTo"}:
        raise SearchFailure(400, "INVALID_QUERY", "Only source, q, yearFrom, and yearTo search parameters are supported.")
    source, text = query.get("source"), query.get("q", "")
    if len(query.getlist("source")) != 1 or source not in SOURCES:
        raise SearchFailure(400, "UNSUPPORTED_SOURCE", "Choose Google Search, Google Scholar, or Google Patents.")
    if len(query.getlist("q")) != 1 or not text.strip() or js_length(text) > 300 or re.search(r"[\x00-\x1f\x7f]", text):
        raise SearchFailure(400, "INVALID_QUERY", "Enter a search query of 1–300 characters.")
    years = []
    for key in ("yearFrom", "yearTo"):
        value = query.get(key, "")
        if len(query.getlist(key)) > 1 or value and (not re.fullmatch(r"[0-9]{4}", value) or not 1000 <= int(value) <= datetime.now(timezone.utc).year + 1):
            raise SearchFailure(400, "INVALID_YEAR", "Use a four-digit year no later than next year.")
        years.append(int(value) if value else None)
    if all(years) and years[0] > years[1]:
        raise SearchFailure(400, "INVALID_YEAR_RANGE", "The starting year must not be after the ending year.")
    if source == "google" and any(years):
        raise SearchFailure(400, "UNSUPPORTED_FILTER", "Year filters are available for Scholar and patent searches in this connection. Remove the year filters for Google Search.")
    return source, text.strip(), *years


def provider_failure(status, message, retry):
    if status in {401, 403} or re.search(r"invalid api key|unauthorized|api key.*(?:invalid|permission)", message, re.I):
        return SearchFailure(503, "CONNECTION_AUTH_FAILED", "SerpAPI could not authenticate this connection. Update the key in Integrations.")
    if status == 429 or re.search(r"run out of searches|quota|searches.*(?:exhausted|remaining)|too many requests|rate limit", message, re.I):
        if re.search(r"run out of searches|quota|exhausted|no searches|monthly|credits", message, re.I):
            return SearchFailure(503, "PROVIDER_QUOTA_EXCEEDED", "The SerpAPI search allowance is exhausted. Check the provider account or try after its allowance resets.", retry)
        return SearchFailure(503, "PROVIDER_RATE_LIMIT", "SerpAPI is limiting requests. Wait before trying again.", retry)
    if status in {408, 504}:
        return SearchFailure(504, "PROVIDER_TIMEOUT", "The search provider timed out. Try again later.", 30)
    if status >= 500:
        return SearchFailure(502, "PROVIDER_UNAVAILABLE", "SerpAPI is temporarily unavailable. Try again later.", 30)
    return SearchFailure(502, "PROVIDER_REQUEST_REJECTED" if status >= 400 else "PROVIDER_SEARCH_FAILED",
                         "SerpAPI could not complete this search. Check the query or try again later.")


def redact(value, credential):
    if isinstance(value, str):
        if credential:
            escaped = quote(credential, safe="~!*'()-_.")
            value = value.replace(credential, "[redacted]")
            if escaped != credential:
                value = value.replace(escaped, "[redacted]")
        return value
    if isinstance(value, list):
        return [redact(item, credential) for item in value]
    if isinstance(value, dict):
        return {key: redact(item, credential) for key, item in value.items()}
    return value


class ExternalSearch:
    def __init__(self, connections):
        self.connections = connections
        self.cache = OrderedDict()
        self.pending = {}

    async def close(self):
        tasks = list(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def request(self, params, key, identity):
        source, text, year_from, year_to = params
        name, engine, site, docs = SOURCES[source]
        params = {"engine": engine, "q": text, "api_key": key, "hl": "en", "num": "20"}
        if source == "scholar":
            params.update({field: str(value) for field, value in (("as_ylo", year_from), ("as_yhi", year_to)) if value})
        if source == "patents":
            params.update(patents="true", scholar="false")
            if year_from:
                params["after"] = f"publication:{year_from}0101"
            if year_to:
                params["before"] = f"publication:{year_to}1231"
        try:
            async with asyncio.timeout(20):
                async with self.connections.client.stream("GET", "https://serpapi.com/search.json", params=params,
                                                          headers={"Accept": "application/json"}, follow_redirects=False, timeout=20) as response:
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw) + len(chunk) > 2_000_000:
                            raise SearchFailure(413, "SOURCE_TOO_LARGE", "The search response exceeds the metadata size limit.")
                        raw.extend(chunk)
                    try:
                        data = json.loads(raw)
                    except (ValueError, RecursionError) as exc:
                        if response.is_success:
                            raise SearchFailure(502, "SOURCE_INVALID_RESPONSE", "SerpAPI returned unreadable JSON metadata.") from exc
                        data = {}
                    message = data.get("error") if isinstance(data, dict) else None
                    message = message if isinstance(message, str) else ""
                    status = child(data, "search_metadata").get("status")
                    no_results = status == "Success" and (re.search(r"fully empty", str(child(data, "search_information").get("organic_results_state", "")), re.I)
                                 or re.search(r"(?:hasn.t returned|no|has not returned) any results|no results", message, re.I))
                    if not response.is_success or (message and not no_results) or status in ("Error", "Processing", "Queued"):
                        hint = numeric(response.headers.get("retry-after"), 30) or 30
                        raise provider_failure(response.status_code, message, min(300, max(1, hint)))
            warnings = list(WARNINGS)
            if source == "scholar":
                warnings.append("Scholar may return articles, books, preprints, or other scholarly works. A PDF link does not establish open access or permission to reuse.")
            if source == "patents":
                warnings.append("Patent publication metadata are returned. Legal status, claim scope, novelty, and clinical effectiveness have not been assessed.")
            result = redact({**normalize(source, data), "query": text, "source": name, "sourceId": source, "yearFrom": year_from,
                             "yearTo": year_to, "provider": "SerpAPI", "providerType": "third-party", "mode": "api", "retrievedAt": utc_now(),
                             "warnings": warnings, "documentation": docs, "externalSearchUrl": site + "?" + urlencode({"q": text})}, key)
            if len(self.cache) >= 80:
                self.cache.popitem(last=False)
            self.cache[identity] = (time.monotonic() + 120, result)
            return result
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise provider_failure(504, "", 30) from exc
        except httpx.RequestError as exc:
            raise SearchFailure(502, "PROVIDER_UNAVAILABLE", "SerpAPI could not be reached. Try again later.") from exc
        finally:
            self.pending.pop(identity, None)

    async def dispatch(self, request):
        args, key = None, ""
        try:
            args = arguments(request.query_params)
            try:
                token = workspace_token(request)
            except APIError as cause:
                raise SearchFailure(401, "INVALID_WORKSPACE", "A valid browser workspace is required. Refresh the application.") from cause
            try:
                credential = await self.connections.vault.apply(token, "serpapi", "get") or {}
            except (APIError, OSError, sqlite3.Error, ValueError) as exc:
                raise SearchFailure(503, "CONNECTION_UNAVAILABLE", "The private SerpAPI connection could not be read. Check Integrations.") from exc
            key = credential.get("apiKey", "")
            key = key.strip() if isinstance(key, str) else ""
            if not key:
                raise SearchFailure(503, "CONNECTION_REQUIRED", "Connect a SerpAPI key in Integrations to retrieve Google, Scholar, and patent results inside the app.")
            if len(key) > 512 or re.search(r"[\x00-\x20\x7f]", key):
                raise SearchFailure(503, "CONNECTION_AUTH_FAILED", "The saved SerpAPI key is invalid. Update it in Integrations.")
            account = sha256(key)
            identity = (account, sha256(token), *args)
            cached = self.cache.get(identity)
            if cached and cached[0] > time.monotonic():
                return JSONResponse({**cached[1], "cached": True})
            self.cache.pop(identity, None)
            if identity not in self.pending:
                if len(self.pending) >= 4 or sum(id_[0] == account for id_ in self.pending) >= 2:
                    raise SearchFailure(503, "PROVIDER_BUSY", "The search connection is busy. Try again shortly.", 2)
                task = asyncio.create_task(self.request(args, key, identity))
                task.add_done_callback(lambda finished: None if finished.cancelled() else finished.exception())
                self.pending[identity] = task
            return JSONResponse(await asyncio.shield(self.pending[identity]))
        except SearchFailure as exc:
            data = {"error": str(exc), "code": exc.code, "provider": "SerpAPI"}
            if args:
                data.update(source=SOURCES[args[0]][0], sourceId=args[0], externalSearchUrl=SOURCES[args[0]][2] + "?" + urlencode({"q": args[1]}))
            return JSONResponse(redact(data, key), exc.status, headers={"Retry-After": str(exc.retry)} if exc.retry else {})
