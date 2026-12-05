import asyncio
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from ..core import APIError, compact_json, sha256
from ..intelligence import scientific_terms
from ..jobs import serial_job
from ..knowledge_graph.extract import citation, molecule_identifiers
from ..knowledge_graph.query import GraphView
from ..lab.references import lab_path
from ..statistics_api import summary
from .evidence import excerpts, id_set, make_evidence, reading_value, science_link, text, valid_number

UNAVAILABLE = "A selected source is unavailable in this project."


def status_data(row):
    return (row.get("result") or {}) if row else {}


def source_meta(source):
    raw_year = str(source.get("year") or source.get("pubYear") or "")[:10]
    year = int(raw_year) if re.fullmatch(r"[12][0-9]{3}", raw_year) else None
    return {"year": year, "journal": text(source.get("journal") or source.get("journalTitle"), 140)}


def ordered_digest(packet):
    return sha256(compact_json(sorted((edge["id"], edge["revision"], edge.get("decision")) for edge in packet["edges"])))


class Sources:
    def __init__(self, science, stats, lab_store, owner, project, actor):
        self.science = science
        self.jobs, self.stats, self.lab = science.store, stats, lab_store
        self.graph = science.knowledge_graph.store
        self.owner, self.project, self.actor = owner, project, actor
        self.cache = {}
        self.report = None
        self.documents = []
        self.molecules = []
        self.artifacts = defaultdict(list)
        self.dataset = None

    async def job(self, identity, kind, parent=None):
        if identity not in self.cache:
            self.cache[identity] = await self.jobs.get(self.owner, identity)
        row = self.cache[identity]
        if (not row or row["kind"] != kind or row["status"] != "completed" or row["project_id"] != self.project
                or parent and row["parent_id"] != parent):
            raise APIError(404, UNAVAILABLE)
        return row

    async def require_actor(self):
        if self.actor and not await self.lab.active_actor(self.owner, self.actor):
            raise APIError(403, "The selected laboratory identity no longer has access.")

    async def report_context(self, identity):
        report = await self.job(identity, "report")
        def choices(rows):
            return [{"id": row["id"], "title": row["title"]} for row in rows]
        screening, figures, graph, datasets, analyses = await asyncio.gather(
            self.jobs.children(self.owner, identity, "analysis", completed=True),
            self.jobs.children(self.owner, identity, "figure", completed=True),
            self.graph.versions(self.owner, identity),
            self.stats.store.list(self.owner, identity, "dataset"), self.stats.store.list(self.owner, identity, "analysis"),
        )
        snapshots = await asyncio.gather(*(self.graph.snapshots(self.owner, row["id"]) for row in graph[:5]))
        return {"report": {"id": report["id"], "title": report["title"]}, "screening": choices(screening), "figures": choices(figures),
                "graphs": [{"id": row["id"], "title": "Graph " + row["id"][:10], "createdAt": row["created_at"],
                            "snapshots": lists} for row, lists in zip(graph[:5], snapshots, strict=True)],
                "datasets": [summary(row) for row in datasets if not row["archived"]],
                "analyses": [summary(row) for row in analyses]}

    async def context(self):
        jobs = await self.jobs.list(self.owner, self.project)
        labs = await self.lab.current_versions(self.owner, self.project) if self.actor else []
        return {"reports": [{"id": row["id"], "title": row["title"]} for row in jobs if row["kind"] == "report" and row["status"] == "completed"],
                "documents": [{"id": row["id"], "title": row["title"]} for row in jobs if row["kind"] == "document" and row["status"] == "completed"],
                "molecules": [{"id": row["id"], "title": row["title"]} for row in jobs if row["kind"] == "molecule" and row["status"] == "completed"],
                "laboratory": [{"id": row["record_id"], "revision": row["revision"], "title": row["title"]}
                               for row in labs if reviewed(row)]}

    async def prepare(self, options):
        await self.require_actor()
        report, names, molecule_ids = None, options.documentIds, []
        if options.reportId:
            report = await self.job(options.reportId, "report")
            names = status_data(report).get("documentIds") or report["input"].get("documentIds") or []
            molecule_ids = report["input"].get("moleculeIds") or []
        molecule_ids = list(dict.fromkeys([*molecule_ids, *(item.id for item in options.artifacts if item.kind == "molecule")]))[:5]
        self.report = report
        self.documents = await asyncio.gather(*(self.job(doc, "document") for doc in names[:4]))
        self.molecules = await asyncio.gather(*(self.job(identity, "molecule") for identity in molecule_ids))
        record_pins = []
        for item in options.artifacts:
            if item.kind == "molecule":
                continue
            record, pin = await self.artifact(item, options.reportId)
            self.artifacts[item.kind].append(record)
            record_pins.append(pin)
        if options.calculation:
            self.dataset = await self.stats.record(self.owner, options.reportId, "dataset", options.calculation.datasetId)
            if (self.dataset["archived"] or options.calculation.column not in self.dataset["meta"]["headers"]
                    or self.dataset["meta"]["source"]["kind"] != "upload"):
                raise APIError(422, "Use an active uploaded dataset and an exact numeric column for a new calculation.")
        return {"report": job_pin(report) if report else None, "documents": [job_pin(row) for row in self.documents],
                "molecules": [job_pin(row) for row in self.molecules], "artifacts": record_pins,
                "dataset": {"id": self.dataset["id"], "source": self.dataset["meta"]["source"]} if self.dataset else None}

    async def artifact(self, item, report):
        kind, identity = item.kind, item.id
        if kind in {"screening", "figure"}:
            row = await self.job(identity, "analysis" if kind == "screening" else "figure", report)
            return row, {"kind": kind, **job_pin(row)}
        if kind == "analysis":
            row = await self.stats.record(self.owner, report, "analysis", identity)
            return row, {"kind": kind, "id": identity, "title": row["meta"]["label"], "reportId": report}
        if kind == "lab":
            if not self.actor:
                raise APIError(403, "Open the laboratory with an active access key before selecting its records.")
            head = await self.lab.head(self.owner, self.project, identity)
            row = await self.lab.version(self.owner, self.project, identity, item.revision) if head else None
            if not row or head["revision"] != item.revision or not reviewed({**row, "kind": head["kind"]}):
                raise APIError(404, "Choose a current, independently reviewed experiment revision in this project.")
            return row, {"kind": kind, "id": identity, "title": row["title"], "revision": row["revision"], "digest": row["digest"]}
        version_id = item.parentId if kind == "snapshot" else identity
        version = await self.graph.version(self.owner, version_id)
        if (not version or version["project_id"] != self.project or version["report_id"] != report or version["deleted"]):
            raise APIError(404, UNAVAILABLE)
        snapshot = None
        if kind == "snapshot":
            found = await self.graph.snapshots(self.owner, version_id, identity=identity)
            if not found:
                raise APIError(404, UNAVAILABLE)
            snapshot = found[0]
        packet = await self.graph.graph(self.owner, version_id, fresh=True)
        proof = {"version": version_id, "decisionDigest": ordered_digest(packet),
                 "snapshotDigest": sha256(compact_json(snapshot["data"])) if snapshot else None}
        return {"version": version, "snapshot": snapshot, "packet": packet}, {
            "kind": kind, "id": identity, "title": snapshot["label"] if snapshot else "Graph " + identity[:10], **proof}

    def document_evidence(self, query):
        terms = set(scientific_terms(query, True))
        found = []
        for doc in self.documents:
            result = status_data(doc)
            source = result.get("source") or {}
            sections = [row for row in result.get("sections", [])[:30]
                        if re.search(r"abstract|results|findings|discussion|conclusion|summary", str(row.get("title", "")), re.I)]
            ranked = sorted(sections, key=lambda row: -len(terms & set(scientific_terms(text(row.get("text"), 1600), True))))
            section = ranked[0] if ranked else {}
            quote = excerpts(section.get("text"), terms)
            registered = {**source_meta(source), "abstract": any("abstract" in str(row.get("title", "")).lower() for row in sections),
                          "section": text(section.get("title"), 120)}
            citation_source = {**citation(doc, section.get("location")), **{key: source.get(key) for key in ("doi", "pmid", "pmcid")}}
            found.append(make_evidence("document-passage" if quote else "metadata", doc["title"], doc["id"], quote=quote,
                                       source=citation_source, href=science_link(doc["id"], "literature"), verification="source-matched",
                                       method="extracted-document", metadata=registered))
        measured = [row for doc in [*self.documents, *([self.report] if self.report else [])] for row in measurement_records(doc)]
        measured.sort(key=lambda row: (-len(terms & set(scientific_terms(row["title"], True))), row["id"]))
        return [*found[:4], *measured[:8]]

    def screening_evidence(self, query):
        found, conflicts, excluded = [], [], []
        terms = set(scientific_terms(query, True))
        for run in self.artifacts["screening"]:
            result = serial_job(run, True)["result"]
            reviewed = {item["studyId"]: item["decision"] for item in result.get("screeningHistory", [])}
            for row in result.get("studies", [])[:20]:
                source = row.get("source", {})
                item = row.get("abstractEvidence") or {}
                meta = {**source_meta(source), "abstract": bool(item.get("quote")), "review": reviewed.get(row["id"]),
                        "designs": [row["design"]["id"]] if row.get("design") else [],
                        "missingMethods": (row.get("evidenceAssessment") or {}).get("missingMarkers", [])[:8]}
                passage = excerpts(item.get("quote"), terms) if not source.get("documentId") else ""
                proof = make_evidence("published-finding" if passage else "metadata", source.get("title"), row["id"],
                                      quote=passage,
                                      source={**source, "location": item.get("location")}, href=science_link(run["id"], "studies"),
                                      method="saved-literature-screening", verification="screened" if meta["review"] == "include"
                                      else "pending", metadata=meta)
                found.append(proof)
                if meta["review"] == "exclude":
                    excluded.extend([row["id"], *proof["identifiers"], *([source["documentId"]] if source.get("documentId") else [])])
            for item in result.get("contradictions", [])[:8]:
                if item.get("status") == "review":
                    conflicts.append({"sources": [proof.get("documentId") for proof in item.get("evidence", [])],
                                      "metric": item.get("metric")})
        found.sort(key=lambda row: (-len(terms & set(scientific_terms(row["title"], True))), row["id"]))
        return found[:8], conflicts, sorted(set(excluded))

    async def chemistry_evidence(self):
        rows, incomplete = [], False
        for molecule in self.molecules[:5]:
            raw = status_data(molecule)
            source = raw.get("source") or {}
            if not raw.get("inchiKey") and raw.get("canonicalSmiles"):
                try:
                    async with asyncio.timeout(12):
                        resolved = await self.science.processor("molecule", {"smiles": raw["canonicalSmiles"], "details": True})
                    if resolved.get("canonicalSmiles") == raw["canonicalSmiles"] and resolved.get("inchiKey"):
                        raw = {**raw, "inchiKey": resolved["inchiKey"]}
                    else:
                        incomplete = True
                except (APIError, TimeoutError):
                    incomplete = True
            keys = {key: source[key] for key in ("provider", "identity", "digest", "notation") if source.get(key)}
            keys.update({key: raw[key] for key in ("formula", "inchiKey") if raw.get(key)})
            identity, aliases = molecule_identifiers(raw)
            rows.append(make_evidence("curated-record", molecule["title"], molecule["id"], source=source,
                                      href=science_link(molecule["id"], "chemistry"), method="rdkit-identity",
                                      identifiers=[*([identity] if identity else []), *aliases],
                                      verification="computed", metadata={**keys, "structure": "structure"}))
        return rows, incomplete

    def figure_evidence(self):
        rows = []
        for job in self.artifacts["figure"]:
            result = status_data(job)
            source = result.get("source", {})
            rows.append(make_evidence("figure", job["title"], job["id"], source=source, href=science_link(job["id"]),
                                      method="saved-figure", verification="source-matched",
                                      metadata={"documentId": source.get("documentId"), "classification": (result.get("classification") or {}).get("kind")}))
            if estimates := result.get("digitizations"):
                latest = estimates[-1]
                rows.append(make_evidence("digitized-estimate", "Digitized chart", job["id"], source=latest.get("evidence") or source,
                                          href=science_link(job["id"], "history", digitization=latest["revision"]),
                                          method="user-assisted-axis-calibration", verification="estimated",
                                          metadata={"revision": latest["revision"], "points": sum(len(series["points"])
                                                    for series in latest["series"])}))
        return rows

    def graph_evidence(self, query):
        rows = []
        for artifact in [*self.artifacts["graph"], *self.artifacts["snapshot"]]:
            version, snapshot = artifact["version"], artifact["snapshot"]
            view = GraphView(artifact["packet"])
            edges = []
            if snapshot:
                edges = [view.edges[key] for key in snapshot["data"]["edges"] if key in view.edges]
            else:
                for root in view.seeds(query)[:3]:
                    edges.extend(view.neighbors(root, 1)["edges"])
            edges = list({edge["id"]: edge for edge in edges}.values())
            edges.sort(key=lambda edge: (not edge["established"], edge["predicate"], edge["id"]))
            for edge in edges[:5]:
                proofs = view.evidence[edge["id"]]
                if not proofs:
                    continue
                sample = next((row for row in proofs if row["polarity"] == "supports"), proofs[0])
                source = sample["source"]
                label = " → ".join((view.entity(edge["subject"])["label"], edge["predicate"], view.entity(edge["object"])["label"]))
                rows.append(make_evidence("graph-link", label, edge["id"], source=source, quote=source.get("quote"),
                                          href=science_link(version["report_id"], "knowledge-graph", version=version["id"], edge=edge["id"],
                                                            **({"snapshot": snapshot["id"]} if snapshot else {})),
                                          method=sample["method"], verification=edge["review"], metadata={
                                              "edgeId": edge["id"], "proofId": sample["id"], "categories": edge["categories"],
                                              "supports": edge["supports"], "contradicts": edge["contradicts"],
                                          }))
        return rows[:8]

    def lab_evidence(self):
        rows = []
        for record in self.artifacts["lab"]:
            data = record["entry"]["data"]
            observations = data.get("observations", [])
            amended = {item["corrects"] for item in observations if item.get("corrects")}
            for item in [item for item in observations if item["id"] not in amended][:3]:
                if not item["value"]:
                    continue
                try:
                    number = float(Decimal(item["value"]))
                except (InvalidOperation, OverflowError):
                    continue
                if not valid_number(number):
                    continue
                value = {"metric": record["title"], "original": item["value"], "number": number,
                         "unit": item["unit"], "conditions": []}
                rows.append(make_evidence("observation", record["title"], record["record_id"],
                                          source={"location": {"sha256": record["digest"]}},
                                          href=lab_path(self.project, record["record_id"], record["revision"]) + "#observation-" + item["id"],
                                          method="researcher-recorded", verification="independently-reviewed", value=value,
                                          metadata={"reviewedRevision": record["revision"], "observationId": item["id"],
                                                    "corrects": item.get("corrects")}))
        return rows[:6]


def reviewed(row):
    entry = row["entry"]
    return (row["kind"] == "experiment" and row["status"] == "completed" and entry["action"] == "review"
            and entry["data"].get("review", {}).get("decision") == "approve")


def job_pin(row):
    return {"id": row["id"], "title": row["title"], "revision": row["revision"]}


def measurement_records(doc):
    kind_map = {"measured": "observation", "calculated": "calculation", "predicted": "prediction", "digitized": "digitized-estimate"}
    for reading in status_data(doc).get("measurements", [])[:60]:
        proof = reading.get("evidence") or {}
        location = proof.get("location")
        if not location or reading.get("verificationStatus") == "rejected":
            continue
        kind = kind_map.get(reading.get("dataKind"), "ai-interpretation")
        source = {**proof, "licenseUrl": (status_data(doc).get("source") or {}).get("licenseUrl")}
        yield make_evidence(kind, reading.get("metric"), proof.get("documentId") or doc["id"],
                            quote=proof.get("quote"), source=source, href=science_link(doc["id"], "experimental-data", measurement=reading["id"]),
                            method=reading.get("method") or "extracted-measurement", verification=reading.get("verificationStatus", "pending"),
                            value=reading_value(reading), metadata={"readingId": reading["id"]})


def statistics_evidence(artifact, report):
    result = artifact["result"] if "result" in artifact else artifact["payload"]["result"]
    meta = artifact.get("meta") or artifact
    digest = sha256(compact_json([result["engineVersion"], result["spec"], result["metrics"]]))
    for metric in (result.get("metrics") or [])[:7]:
        value = reading_value({"metric": metric["label"], "value": metric["value"], "unit": metric.get("unit", "")})
        if not value:
            continue
        rows = metric.get("rows", result.get("preprocessing", {}).get("usedRows", []))
        yield make_evidence("calculation", metric["label"], artifact["id"], source={"location": {"sha256": digest}},
                            href=science_link(report, "statistics", analysis=artifact["id"]), value=value,
                            method=result["spec"]["method"], verification="computed",
                            metadata={"datasetId": meta["datasetId"], "metricId": metric["id"], "engineVersion": result["engineVersion"],
                                      "contributingRows": rows[:8], "rowCount": len(rows), "interval": metric.get("interval")})
