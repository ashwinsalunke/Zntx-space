import asyncio
import csv
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.core import sha256
from backend.app.jobs import new_job
from backend.app.knowledge_graph.extract import build_graph
from backend.app.knowledge_graph.interpretation import candidate_links, passages
from backend.app.knowledge_graph.model import GraphBuilder, exact_id
from backend.app.knowledge_graph.query import DISPLAY_EDGES, DISPLAY_NODES, GraphView
from backend.app.knowledge_graph.storage import GraphStore
from backend.app.main import create_app
from backend.app.science_storage import ScientificJobs

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "scientific" / "knowledge-graph"
TOKEN = "a" * 64
OWNER = sha256(TOKEN)


def fixture(name="synthetic.tsv", identity="d" * 64):
    path = FIXTURES / name
    with path.open(newline="") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    location = {"fileName": name, "fileId": "file-1", "sha256": sha256(path.read_bytes())}
    return {"id": identity, "title": name, "result": {
        "format": "csv", "source": {"title": name, **location}, "tables": [{
            "id": "table-1", "method": "dataset", "rows": rows, "rowNumbers": list(range(1, len(rows) + 1)),
            "headerRows": 1, "location": location,
        }],
    }}


class KnowledgeGraphModelTest(unittest.TestCase):
    def test_typed_links_keep_polarities_conditions_and_original_coordinates(self):
        output = build_graph({"id": "r", "result": {}}, [fixture()]).data()
        graph = GraphView(output)
        root = graph.named("Cal-A")[0]
        edges = graph.adjacent[root]
        contradictory = next(edge for edge in edges if edge["contradicts"])
        self.assertEqual((contradictory["supports"], contradictory["contradicts"], contradictory["review"]), (1, 1, "needs-review"))
        proofs = graph.evidence[contradictory["id"]]
        self.assertEqual({row["source"]["location"]["line"] for row in proofs}, {2, 3})
        self.assertTrue(all(row["context"]["assay"] == "Optical readout" for row in proofs))
        self.assertEqual(output["omitted"], 2)
        self.assertEqual(len(graph.named("Ambiguous label")), 2)
        self.assertNotEqual(graph.named("Reference protein")[0], graph.named("Reference protein isoform 2")[0])
        self.assertEqual(len(graph.named("Recorded observations agree")), 1)
        evidence = next(row for row in output["evidence"] if row["context"].get("unit") == "AU")
        self.assertEqual((evidence["context"]["value"], evidence["context"]["uncertainty"]), ("7", "± 1 AU"))
        self.assertEqual(graph.pathways(root, 3), [])

    def test_distinct_stereochemistry_isoforms_species_and_salts(self):
        choices = ["JVTAAEKCZFNVCJ-REOHCLBHSA-N", "JVTAAEKCZFNVCJ-UWTATZPHSA-N", "NGSFWBMYFKHRBD-UHFFFAOYSA-M"]
        graph = GraphBuilder()
        ids = [graph.add_node("compound", "Shared synonym", f"source-{index}",
                              primary=exact_id("compound", "inchi:" + key)) for index, key in enumerate(choices)]
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual(graph.add_node("compound", "New display spelling", "alt", primary=("inchi", choices[0])), ids[0])
        protein = exact_id("protein", "uniprot:P00519")
        isoform = exact_id("protein", "uniprot:P00519-2")
        self.assertNotEqual(protein, isoform)
        self.assertNotEqual(graph.add_node("protein", "Kinase", "a", primary=protein, qualifier="Human"),
                            graph.add_node("protein", "Kinase", "b", primary=protein, qualifier="Mouse"))
        self.assertIsNone(exact_id("protein", "pubchem:2519"))
        self.assertEqual(exact_id("compound", "ChEBI:27732"), ("chebi", "CHEBI:27732"))

    def test_known_structure_crosswalk_merges_exact_link_and_splits_conflicting_mapping(self):
        graph = GraphBuilder()
        same_cid = ("pubchem", "2519")
        first = graph.add_node("compound", "Caffeine", "one", primary=("inchi", "RYYVLZVUVIJVGH-UHFFFAOYSA-N"),
                               identifiers=[same_cid], validated_crosswalk=True)
        self.assertEqual(graph.add_node("compound", "Compound in table", "two", primary=same_cid), first)
        second = graph.add_node("compound", "Different structure", "three", primary=("inchi", "JVTAAEKCZFNVCJ-UWTATZPHSA-N"),
                                identifiers=[same_cid], validated_crosswalk=True)
        self.assertNotIn(graph.add_node("compound", "Unresolved table label", "four", primary=same_cid), (first, second))
        self.assertTrue(graph.data()["warnings"])

    def test_unidentified_pdf_keeps_its_document_type(self):
        document = fixture()
        document["result"].update(format="pdf", tables=[])
        output = build_graph({"id": "r", "result": {}}, [document]).data()
        self.assertEqual([node["kind"] for node in output["entities"]], ["document"])

    def test_gemini_candidates_require_an_exact_labeled_passage_and_stay_proposed(self):
        document = fixture()
        sentence = "The record lists cellulose as an excipient in Example batch. A separate statement ends here."
        document["result"]["sections"] = [{"id": "section-1", "text": sentence, "location": {"page": 3}}]
        graph = GraphBuilder()
        fields = {"sourceKey": "P1", "subject": "Example batch", "subjectKind": "formulation", "predicate": "contains-excipient",
                  "object": "cellulose", "objectKind": "excipient", "quote": sentence.split(".")[0] + ".", "polarity": "supports"}
        candidate_links(graph, {"candidates": [fields, {**fields, "object": "invented"}, {**fields, "sourceKey": "P9"},
                                                {**fields, "quote": "A separate statement ends here."}]}, passages([document]))
        result = graph.data()
        self.assertEqual(result["omitted"], 3)
        self.assertEqual(result["evidence"][0]["source"]["location"]["page"], 3)
        self.assertEqual(result["evidence"][0]["status"], "needs-review")
        result["edges"][0]["decision"] = "verified"
        view = GraphView(result)
        self.assertEqual(view.pathways(view.named("Example batch")[0], 2), [])

    def test_bounded_expansion_preserves_evidence_for_each_step(self):
        graph = GraphBuilder()
        papers = [graph.add_node("paper", f"Evidence {index}", f"paper-{index}") for index in range(150)]
        for index, source in enumerate(papers[:40]):
            for target in papers[index * 3 + 1: index * 3 + 14]:
                graph.add_edge(source, "cites", target, {"sourceId": f"original-{index}"})
        view = GraphView(graph.data())
        selected = view.neighbors(papers[0], 3)
        self.assertTrue(selected["truncated"])
        self.assertLessEqual(len(selected["nodes"]), DISPLAY_NODES)
        self.assertLessEqual(len(selected["edges"]), DISPLAY_EDGES)
        paths = view.pathways(papers[0], 3)
        self.assertTrue(paths and all(step["evidence"] for path in paths for step in path["steps"]))
        chain = GraphBuilder()
        nodes = [chain.add_node("paper", label, label) for label in ("First", "Second", "Third")]
        for left, right in zip(nodes, nodes[1:]):
            chain.add_edge(left, "cites", right, {"sourceId": left})
        self.assertTrue(GraphView(chain.data()).pathways(nodes[0], 2)[1]["inferred"])


async def seed(settings):
    jobs = ScientificJobs(settings, None)
    report_ids = []
    for project in ("optics", "replication"):
        raw = await jobs.create(new_job(OWNER, project, "document", "Graph fixture", {}, [project, "source"]))
        result = fixture(identity=raw["id"])["result"]
        result["sections"] = [{"id": "section-1", "text": "The fixture describes two optical preparations for comparison.",
                               "location": {"page": 1}}]
        await jobs.patch(raw, {"status": "completed", "result": result})
        row = await jobs.create(new_job(OWNER, project, "report", "Graph fixture report", {}, [project, "report"]))
        await jobs.patch(row, {"status": "completed", "result": {"documentIds": [raw["id"]], "moleculeIds": []}})
        report_ids.append(row["id"])
    return report_ids


class KnowledgeGraphApiTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings.load({"SCRAPETX_PYTHON_SCIENCE": "1", "SCIENTIFIC_SERVICE_TOKEN": "s" * 32,
                                       "SCIENTIFIC_SERVICE_URL": "http://127.0.0.1:9191",
                                       "AI_PROVIDER": "google", "AI_MODEL": "synthetic", "AI_API_KEY": "test-provider"}, self.folder)
        self.ids = asyncio.run(seed(self.settings))
        self.provider_calls = []

        def provider(request):
            self.provider_calls.append(request.url.host)
            return httpx.Response(503, json={"error": "synthetic outage"})

        self.app = create_app(self.settings, service_transport=httpx.MockTransport(provider))
        self.client = self.enterContext(TestClient(self.app))
        self.scope = {"X-Workspace-Token": TOKEN}
        for project in ("optics", "replication"):
            self.client.put("/api/records/projects/" + project, headers=self.scope, json={"type": "research-project", "title": project})

    def link(self, index=0):
        return "/api/scientific/knowledge-graph/" + self.ids[index]

    def build(self, index=0, **options):
        response = self.client.post(self.link(index) + "/versions", headers=self.scope, json=options)
        self.assertIn(response.status_code, (200, 202), response.text)
        job_id = response.json()["id"]
        for _ in range(120):
            job = self.client.get("/api/scientific/jobs/" + job_id, headers=self.scope).json()
            self.assertNotEqual(job["status"], "failed", job.get("error"))
            if job["status"] == "completed":
                return self.link(index) + "/versions/" + job_id, job
            time.sleep(.025)
        self.fail("Graph job did not complete")

    def test_graph_jobs_dedupe_and_evidence_exports_stay_scoped(self):
        path, job = self.build()
        _, repeated = self.build()
        self.assertEqual(job["id"], repeated["id"])
        self.assertEqual(job["result"]["relationships"], 16)
        filters = {"q": "Optical A", "depth": 2}
        view = self.client.get(path, headers=self.scope, params=filters).json()
        contested = next(edge for edge in view["edges"] if edge["contradicts"])
        proof = self.client.get(path + "/edges/" + contested["id"], headers=self.scope).json()
        self.assertTrue(proof["evidence"][0]["source"]["quote"])
        exported = self.client.get(path + "/export", headers=self.scope).json()
        self.assertFalse(any("quote" in item["source"] for edge in exported["relationships"] for item in edge["evidence"]))
        claim = next(node for node in exported["nodes"] if node["kind"] == "claim")
        self.assertTrue(claim["label"].startswith("Claim "))
        self.assertFalse(any(name["namespace"] == "alias" for name in claim["names"]))
        report_scope = self.client.get(path, headers={**self.scope, "X-Research-Project": "replication"})
        self.assertEqual(report_scope.status_code, 404)
        self.assertEqual(self.client.get(path, headers={"X-Workspace-Token": "b" * 64}).status_code, 404)
        self.assertEqual(self.client.get(path, headers=self.scope, params={"depth": 4}).status_code, 422)
        self.assertEqual(self.client.get(self.link(), headers=self.scope).json()["versions"][0]["id"], job["id"])

    def test_review_and_memory_are_explicit_and_revocable(self):
        first, _ = self.build()
        second, _ = self.build(1)
        selection = self.client.get(first, headers=self.scope, params={"q": "Preparation A"}).json()
        edge = next(item for item in selection["edges"] if item["predicate"] == "contains-excipient")
        endpoint = first + "/edges/" + edge["id"] + "/reviews"
        request = {"revision": 0, "decision": "verified", "note": "Checked the original preparation row."}
        self.assertEqual(self.client.post(endpoint, headers=self.scope, json=request).status_code, 201)
        self.assertEqual(self.client.post(endpoint, headers=self.scope, json=request).status_code, 409)
        save = self.client.post(first + "/snapshots", headers=self.scope, json={"label": "Reviewed preparation", "root": selection["root"], "shared": True})
        self.assertEqual(save.status_code, 201, save.text)
        saved = first + "/snapshots/" + save.json()["id"]
        research = second + "/research"
        question = {"q": "Preparation A", "depth": 2}
        self.assertEqual(self.client.post(research, headers=self.scope, json=question).json()["memory"], [])
        memory = self.client.post(research, headers=self.scope, json={**question, "includeMemory": True}).json()["memory"]
        self.assertEqual(memory[0]["snapshot"], "Reviewed preparation")
        self.assertTrue(memory[0]["paths"][0]["steps"][0]["evidence"])
        self.assertEqual(self.client.delete(saved, headers=self.scope).status_code, 200)
        self.assertEqual(self.client.post(research, headers=self.scope, json={**question, "includeMemory": True}).json()["memory"], [])
        self.assertEqual(self.client.delete(first, headers=self.scope).status_code, 200)
        self.assertEqual(self.client.get(first, headers=self.scope).status_code, 404)
        rebuilt, _ = self.build()
        self.assertNotEqual(first, rebuilt)

    def test_consent_gates_provider_and_outage_preserves_deterministic_inputs(self):
        self.assertEqual(self.client.post(self.link() + "/versions", headers=self.scope, json={"aiMode": "text"}).status_code, 403)
        self.assertEqual(self.provider_calls, [])
        _, job = self.build(aiMode="text", shareWithAi=True)
        self.assertTrue(self.provider_calls and set(self.provider_calls) == {"generativelanguage.googleapis.com"})
        self.assertIn("deterministic graph", job["result"]["warnings"][0])
        self.assertEqual(job["result"]["relationships"], 16)

    def test_stale_lease_cannot_publish_after_cancel(self):
        async def exercise():
            jobs = ScientificJobs(self.settings, None)
            store = GraphStore(jobs)
            seed_job = new_job(OWNER, "optics", "knowledge-graph", "Cancelled graph", {}, ["cancel"])
            seed_job["parent_id"] = self.ids[0]
            row = await jobs.create(seed_job)
            claim = await jobs.patch(row, {"status": "running", "attempt": 1, "lease_until": "2099-01-01T00:00:00Z"})
            await jobs.patch(claim, {"status": "cancelled", "lease_until": None})
            result = {**GraphBuilder().data(), "meta": {}}
            self.assertFalse(await store.publish(claim, result))
            self.assertIsNone(await store.version(OWNER, claim["id"]))
        asyncio.run(exercise())
