import asyncio

from ..core import APIError
from ..jobs import new_job
from ..scientific_report import extraction_signature, report_inputs
from ..statistics_store import StatisticsStore
from .extract import build_graph
from .interpretation import interpret
from .model import VERSION, digest
from .storage import GraphStore

TITLE = "Knowledge Graph build"


class GraphService:
    def __init__(self, science):
        self.science = science
        self.jobs = science.store
        self.store = GraphStore(self.jobs)
        self.statistics = StatisticsStore(science.runner.directory, self.jobs.rest)

    async def submit(self, report, use_ai):
        if not self.science.runner.native:
            raise APIError(503, "Start the scientific processing service to build a knowledge graph.")
        if use_ai and not self.science.ai_enabled:
            raise APIError(503, "Configure ScrapeTx AI to interpret excerpts or build a deterministic graph.")
        owner, project, report_id = (report[key] for key in ("workspace_hash", "project_id", "id"))
        document_ids = report["result"]["documentIds"]
        molecule_ids = report["result"]["moleculeIds"]
        documents, molecules, research, records, versions = await asyncio.gather(
            report_inputs(self.jobs, owner, project, document_ids, "document"),
            report_inputs(self.jobs, owner, project, molecule_ids, "molecule"),
            self.jobs.children(owner, report_id, "analysis", completed=True, limit=1),
            self.statistics.list(owner, report_id, "analysis"),
            self.store.versions(owner, report_id),
        )
        ai = extraction_signature(self.science.ai) if use_ai else ""
        inputs = {"aiMode": "text" if use_ai else "off", "aiSignature": ai, "reportRevision": report["revision"],
                  "documents": {item["id"]: item["revision"] for item in documents},
                  "molecules": {item["id"]: item["revision"] for item in molecules},
                  "statistics": [item["id"] for item in records[:4]], "analysis": research[0]["id"] if research else None}
        if research:
            linked = await self.jobs.get(owner, research[0]["id"])
            inputs["analysisRevision"] = linked["revision"]
        fingerprint = digest(VERSION, report_id, inputs)
        inputs["fingerprint"] = fingerprint
        for generation in range(12):
            row = new_job(owner, project, "knowledge-graph", TITLE, inputs, [VERSION, fingerprint, generation])
            row["parent_id"] = report_id
            prior = await self.store.version(owner, row["id"])
            if prior and prior["deleted"]:
                continue
            if len(versions) >= 10 and not prior:
                raise APIError(429, "This report already has 10 graph versions. Remove a version before building another.")
            return await self.science.runner.submit(row)
        raise APIError(429, "This source selection has reached its graph rebuild limit.")

    async def run(self, job, progress, usage):
        owner, project, report_id = (job[key] for key in ("workspace_hash", "project_id", "parent_id"))
        source = job["input"]
        await progress(26, "Loading report evidence")
        [report] = await report_inputs(self.jobs, owner, project, [report_id], "report")
        documents, molecules, analyses = await asyncio.gather(
            report_inputs(self.jobs, owner, project, list(source["documents"]), "document"),
            report_inputs(self.jobs, owner, project, list(source["molecules"]), "molecule"),
            asyncio.gather(*(self.statistics.get(owner, report_id, "analysis", item) for item in source["statistics"])),
        )
        if (report["revision"] != source["reportRevision"]
                or any(row["revision"] != source["documents"][row["id"]] for row in documents)
                or any(row["revision"] != source["molecules"][row["id"]] for row in molecules)
                or any(record is None for record in analyses)):
            raise APIError(409, "The report evidence changed. Build a fresh graph from the current version.")
        dataset_ids = sorted({row["meta"]["datasetId"] for row in analyses})
        datasets = await asyncio.gather(*(self.statistics.get(owner, report_id, "dataset", item) for item in dataset_ids))
        literature = None
        if source["analysis"]:
            [literature] = await report_inputs(self.jobs, owner, project, [source["analysis"]], "analysis")
            if literature["parent_id"] != report_id or literature["revision"] != source["analysisRevision"]:
                raise APIError(409, "Literature screening changed. Build a fresh graph from the current evidence.")
        await progress(55, "Linking scientific records and exact identifiers")
        graph = await asyncio.to_thread(build_graph, report, documents, molecules, analyses,
                                        dict(zip(dataset_ids, datasets, strict=True)), literature)
        if source["aiMode"] == "text":
            if not self.science.ai_enabled or source["aiSignature"] != extraction_signature(self.science.ai):
                raise APIError(409, "The AI connection changed. Authorize a new extraction or build a deterministic graph.")
            await progress(72, "Checking authorized excerpts for review candidates")
            await interpret(graph, self.science.ai, documents, usage)
        await progress(92, "Saving entities and source-linked relationships")
        packet = graph.data()
        packet["meta"] = {"title": TITLE, "version": VERSION, "fingerprint": source["fingerprint"],
                          "entities": len(packet["entities"]), "relationships": len(packet["edges"]),
                          "evidence": len(packet["evidence"]), "warnings": packet.pop("warnings"),
                          "omitted": packet.pop("omitted"), "aiMode": source["aiMode"]}
        return packet
