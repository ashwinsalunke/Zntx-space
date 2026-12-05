import asyncio
import re
from urllib.parse import quote, urlencode

from ..core import APIError, compact_json, sha256
from ..jobs import JOB_ID, serial_job
from ..knowledge_graph.model import clean, https
from .model import LINK_KINDS, identifier, integer, invalid, object_fields, sequence, short

SOURCE_ID = re.compile(r"[A-Za-z0-9._:-]{1,180}\Z")
JOB_KINDS = {"document", "report", "molecule", "figure"}
SUBTYPES = {
    "file": "document", "measurement": "document", "digitized": "figure",
    "dataset": "report", "analysis": "report", "graph": "report",
    "snapshot": "graph", "entity": "graph",
}
SOURCE_TAB = {"measurement": "experimental-data", "report": "overview", "molecule": "chemistry",
              "dataset": "statistics", "analysis": "statistics", "graph": "knowledge-graph", "entity": "knowledge-graph",
              "snapshot": "knowledge-graph", "digitized": "figure-intelligence"}
UNAVAILABLE = "This source is unavailable in the selected project."


def lab_path(project, identity=None, revision=None):
    params = {"lab": "1", "project": project}
    if identity:
        params["record"] = identity
    if revision:
        params["revision"] = revision
    return "/projects?" + urlencode(params)


def science_url(job, tab=None, **params):
    return "/scientific-report?" + urlencode({"job": job, **({"tab": tab} if tab else {}), **params})


def make_link(spec, label, *, href="", data_kind="recorded", details=None):
    if isinstance(label, str) and not clean(label):
        label = spec["kind"].capitalize()
    return {"key": sha256(compact_json([spec.get(key, "") for key in ("kind", "id", "parentId", "url")])),
            **spec, "label": clean(label) or "Linked source", "href": href, "dataKind": data_kind, "details": details or {}}


def entry(kind, item, *, parent=None, label=None, **extras):
    return {"kind": kind, "id": item["id"], **({"parentId": parent} if parent else {}),
            "label": clean(label or item.get("title") or item.get("label") or item.get("name")) or item["id"], **extras}


def located(reading):
    return {**{key: reading[key] for key in ("id", "metric", "label", "value", "originalValue", "unit", "dataKind",
                                             "method", "uncertainty", "conditions", "verificationStatus") if key in reading},
            "evidence": source_location(reading.get("evidence", {}))}


def source_location(source):
    return {name: source[name] for name in ("title", "sourceId", "url", "location", "license", "licenseUrl", "dimensions")
            if name in source}


class LabReferences:
    def __init__(self, science, statistics, workspace, lab, token, owner, project, project_data):
        self.science, self.statistics, self.workspace, self.lab = science, statistics, workspace, lab
        self.token, self.owner, self.project, self.project_data = token, owner, project, project_data
        self.graph = science.knowledge_graph.store
        self.cache = {}

    async def job(self, identity, kind):
        key = ("job", identity)
        if key not in self.cache:
            self.cache[key] = await self.science.store.get(self.owner, identifier(identity, JOB_ID))
        row = self.cache[key]
        if not row or row["project_id"] != self.project or row["kind"] != kind or row["status"] != "completed":
            raise APIError(404, UNAVAILABLE)
        return row

    async def graph_version(self, identity):
        key = ("graph", identity)
        if key not in self.cache:
            self.cache[key] = await self.graph.version(self.owner, identifier(identity, JOB_ID))
        version = self.cache[key]
        if not version or version.get("deleted") or version["project_id"] != self.project:
            raise APIError(404, UNAVAILABLE)
        await self.job(version["report_id"], "report")
        return version

    def belongs(self, row, kind):
        ids = row.get("projectIds") if row else None
        screened = self.project_data.get("papers")
        return bool(row and (isinstance(ids, list) and self.project in ids
                            or kind == "paper" and isinstance(screened, dict) and row["id"] in screened))

    async def candidates(self, kind, parent):
        if kind in {"paper", "note"}:
            items = await self.workspace.list(self.token, {"paper": "papers", "note": "notes"}[kind])
            return [entry(kind, item) for item in items if self.belongs(item, kind)][:60]
        if kind in JOB_KINDS:
            rows = await self.science.store.list(self.owner, self.project)
            return [entry(kind, item) for item in rows if item["kind"] == kind and item["status"] == "completed"][:60]
        if kind not in SUBTYPES:
            raise invalid("Choose a supported attachment type.")
        if not parent:
            return []
        parent = identifier(parent, JOB_ID)
        if kind in {"snapshot", "entity"}:
            version = await self.graph_version(parent)
            if kind == "snapshot":
                return [entry(kind, row, parent=parent) for row in await self.graph.snapshots(self.owner, parent)]
            graph = await self.graph.graph(self.owner, version["id"])
            return [entry(kind, row, parent=parent, label=f'{row["label"]} · {row["kind"]}')
                    for row in graph["entities"] if row["kind"] in {"compound", "drug", "excipient", "paper", "trial"}][:120]
        job = await self.job(parent, SUBTYPES[kind])
        if kind in {"dataset", "analysis"}:
            rows = await self.statistics.list(self.owner, parent, kind)
            return [entry(kind, row, parent=parent, label=row["meta"].get("name") or row["meta"].get("label"))
                    for row in rows]
        if kind == "graph":
            return [entry(kind, row, parent=parent, label="Knowledge graph · " + row["id"][:10])
                    for row in await self.graph.versions(self.owner, parent) if not row["deleted"]]
        if kind == "file":
            return [entry(kind, row, parent=parent) for row in job["input"].get("files", [])]
        if kind == "measurement":
            return [entry(kind, row, parent=parent, label=row.get("label") or row.get("metric") or row.get("endpoint"))
                    for row in job["result"].get("measurements", [])][:120]
        return [entry(kind, {"id": str(row["revision"])}, parent=parent, label=f'Digitization · revision {row["revision"]}')
                for row in job["result"].get("digitizations", [])]

    async def resolve_links(self, supplied, previous):
        prior = {ref["key"]: ref for ref in previous}
        result = []
        keys = set()
        for item in sequence(supplied, 24, "A record"):
            if isinstance(item, dict) and set(item) == {"key"}:
                key = item["key"]
                if not isinstance(key, str) or key not in prior:
                    raise invalid("A saved source identifier was not found in this revision.")
                resolved = prior[key]
            else:
                resolved = await self.resolve(item)
            if resolved["key"] in keys:
                raise invalid("A source can only be linked once per record.")
            keys.add(resolved["key"])
            result.append(resolved)
        return result

    async def resolve(self, raw):
        raw = object_fields(raw, {"kind", "id", "parentId", "url", "label"})
        kind = raw.get("kind")
        if not isinstance(kind, str) or kind not in LINK_KINDS:
            raise invalid("Choose a supported source type.")
        if kind == "reference":
            url = https(raw.get("url"))
            if not url:
                raise invalid("Supply a secure HTTPS URL for the source reference.")
            label = short(raw.get("label", ""), "Reference label", 160, required=True)
            return make_link({"kind": kind, "url": url}, label, href=url, data_kind="researcher-supplied")
        identity = (short(raw.get("id"), "Source identifier", 512, required=True) if kind in {"paper", "note"}
                    else identifier(raw.get("id"), SOURCE_ID if kind in {"file", "measurement", "digitized"} else JOB_ID))
        spec = {"kind": kind, "id": identity}
        if kind in {"paper", "note"}:
            record = await self.workspace.get(self.token, "papers" if kind == "paper" else "notes", identity)
            if not self.belongs(record, kind):
                raise APIError(404, UNAVAILABLE)
            fields = {"modifiedAt": record["updatedAt"], "recordDigest": sha256(compact_json(record))}
            fields.update({key: record[key] for key in ("doi", "pmid", "pmcid") if isinstance(record.get(key), str)})
            external = https(record.get("url")) or https(record.get("sourceUrl"))
            if kind == "paper" and isinstance(fields.get("doi"), str) and re.fullmatch(r"10\.[0-9]{4,9}/\S{1,185}", fields["doi"]):
                external = "https://doi.org/" + quote(fields["doi"], safe="/")
            href = ("/notebooks/" + quote(identity, safe="") if record.get("type") == "research-notebook"
                    else "/library?" + urlencode({"item": kind + ":" + identity}))
            if external and kind == "paper":
                fields["originalSource"] = external
            return make_link(spec, record.get("title"), href=href, details=fields)
        if kind in JOB_KINDS:
            job = await self.job(identity, kind)
            if kind == "molecule":
                source = {key: value for key, value in job["result"].get("source", {}).items()
                          if key in {"provider", "identity", "url", "inchiKey", "chemblId", "digest", "notation", "smiles"}}
                return make_link(spec, job["title"], href=science_url(identity, "chemistry"),
                                 data_kind="calculated", details=source)
            if kind == "figure":
                pairs = job.get("result") or {}
                return make_link(spec, job["title"], href=science_url(identity), data_kind="extracted",
                                 details={"source": source_location(pairs.get("source", {})), "parentReportId": job.get("parent_id")})
            return make_link(spec, job["title"], href=science_url(identity, SOURCE_TAB.get(kind)),
                             data_kind="extracted", details={"files": job["input"].get("files", []),
                                                             "documentIds": job["input"].get("documentIds", [])})
        parent = identifier(raw.get("parentId"), JOB_ID)
        spec["parentId"] = parent
        if kind in {"graph", "snapshot", "entity"}:
            version = await self.graph_version(identity if kind == "graph" else parent)
            report = version["report_id"]
            if kind == "graph" and report != parent:
                raise APIError(404, UNAVAILABLE)
            url = science_url(report, "knowledge-graph", version=version["id"])
            details = {"versionId": version["id"], "reportId": report}
            if kind == "snapshot":
                rows = await self.graph.snapshots(self.owner, version["id"], identity=identity)
                if not rows:
                    raise APIError(404, UNAVAILABLE)
                return make_link(spec, rows[0]["label"], href=url + "&snapshot=" + identity, details=details)
            if kind == "entity":
                from ..knowledge_graph.query import GraphView

                view = GraphView(await self.graph.graph(self.owner, version["id"], fresh=True))
                entity = view.entity(identity, detail=True)
                if entity["kind"] not in {"compound", "drug", "excipient", "paper", "trial"}:
                    raise invalid("Select a chemical identity or literature record from this graph.")
                names = [row for row in entity["names"] if row["namespace"] != "alias"]
                return make_link(spec, entity["label"], href=url + "&entity=" + identity, data_kind="linked-identity",
                                 details={**details, "entityKind": entity["kind"], "identifiers": names,
                                          "qualifier": entity["qualifier"]})
            return make_link(spec, "Knowledge graph " + identity[:10], href=url, details=details)
        job = await self.job(parent, SUBTYPES[kind])
        if kind in {"dataset", "analysis"}:
            row = await self.statistics_record(parent, kind, identity)
            meta = row["meta"]
            return make_link(spec, meta.get("name") or meta.get("label"),
                             href=science_url(parent, "statistics", **{kind: identity}),
                             data_kind="calculated" if kind == "analysis" else (
                                 "observed" if meta["source"]["kind"] == "upload" else "extracted"),
                             details=meta)
        if kind == "file":
            content = next((item for item in job["input"].get("files", []) if item["id"] == identity), None)
            if not content:
                raise APIError(404, UNAVAILABLE)
            return make_link(spec, content["name"], href=science_url(parent), details=content)
        if kind == "measurement":
            reading = next((item for item in job["result"].get("measurements", []) if item["id"] == identity), None)
            if not reading:
                raise APIError(404, UNAVAILABLE)
            return make_link(spec, reading.get("label") or reading.get("endpoint") or "Scientific measurement",
                             href=science_url(parent, "experimental-data", measurement=identity),
                             data_kind=reading.get("dataKind", "extracted"), details=located(reading))
        digitized = next((item for item in job["result"].get("digitizations", []) if str(item["revision"]) == identity), None)
        if not digitized:
            raise APIError(404, UNAVAILABLE)
        return make_link(spec, "Digitized series · revision " + identity, href=science_url(parent, "history", digitization=identity),
                         data_kind="digitized", details={"source": source_location(job["result"].get("source", {})),
                                                         "digest": sha256(compact_json(digitized))})

    async def statistics_record(self, parent, kind, identity):
        await self.job(parent, "report")
        key = (kind, parent, identity)
        if key not in self.cache:
            self.cache[key] = await self.statistics.get(self.owner, parent, kind, identity)
        if not self.cache[key]:
            raise APIError(404, UNAVAILABLE)
        return self.cache[key]

    async def related(self, supplied, allowed, record_id):
        selected = []
        keys = set()
        for value in sequence(supplied, 12, "Related records"):
            value = object_fields(value, {"id", "revision"})
            identity = identifier(value.get("id"))
            revision = integer(value.get("revision"), "Related record revision")
            key = (identity, revision)
            head = await self.lab.head(self.owner, self.project, identity)
            if not head or identity == record_id or head["kind"] not in allowed:
                raise APIError(404, "The linked record is unavailable in the selected project.")
            if key in keys:
                raise invalid("A record revision can only be linked once.")
            version = await self.lab.version(self.owner, self.project, identity, revision)
            if not version:
                raise APIError(404, "The related revision is unavailable.")
            keys.add(key)
            selected.append({"id": identity, "revision": revision, "kind": head["kind"], "digest": version["digest"],
                             "title": version["title"], "status": version["status"],
                             "href": lab_path(self.project, identity, revision)})
        return selected

    async def context(self):
        records, activity, jobs = await asyncio.gather(
            self.lab.records(self.owner, self.project), self.lab.revisions(self.owner, self.project),
            self.science.store.list(self.owner, self.project),
        )
        return {"records": records, "activity": activity, "jobs": [serial_job(row) for row in jobs]}
