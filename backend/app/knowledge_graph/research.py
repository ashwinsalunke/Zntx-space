import asyncio

from ..core import APIError, sha256
from ..ranking import RankRequest
from .extract import citation
from .model import clean, https, normalized
from .query import GraphView


async def literature_for(request, service, report, query):
    jobs = service.jobs
    owner, report_id, project = (report[key] for key in ("workspace_hash", "id", "project_id"))
    inputs = await asyncio.gather(*(jobs.get(owner, identity) for identity in report["result"]["documentIds"]))
    ranked_runs = await jobs.children(owner, report_id, "analysis", completed=True, limit=1)
    sources, entries, prior_ranks = {}, [], {}
    matching_semantics = False
    for doc in inputs:
        if not doc or doc["project_id"] != project or doc["kind"] != "document":
            continue
        sections = doc["result"].get("sections") or []
        first = sections[0] if sections else {}
        sources[doc["id"]] = citation(doc, first.get("location"), first.get("text", "")[:340])
        entries.append({"id": doc["id"], "title": clean(doc["title"]), "text": clean(" ".join(
            section["text"] for section in sections[:3]), 2100), "publicText": ""})
    if ranked_runs:
        run = await jobs.get(owner, ranked_runs[0]["id"])
        if run and run["project_id"] == project:
            queries = (run["result"].get("plan") or {}).get("queries") or []
            matching_semantics = bool(queries and normalized(queries[0].get("query")) == normalized(query)
                                      and (run["result"].get("retrieval") or {}).get("external") == "used")
            decisions = {item["studyId"]: item["decision"] for item in run["result"].get("screeningHistory", [])}
            for study in run["result"].get("studies", [])[:20]:
                external = study.get("source") or {}
                quote = study.get("abstractEvidence") or study.get("evidence") or {}
                if decisions.get(study["id"]) == "exclude" or external.get("documentId"):
                    continue
                identity = study["id"]
                label = clean(study.get("title") or external.get("title"))
                url = https(external.get("url"))
                if not identity or identity in sources or not label or not url:
                    continue
                sources[identity] = {"sourceId": identity, "title": label, "url": url,
                                     "quote": clean(quote.get("quote"), 460), "analysisJobId": run["id"]}
                entries.append({"id": identity, "title": label, "text": sources[identity]["quote"], "publicText": ""})
                prior_ranks[identity] = (study.get("ranks") or {}).get("semanticRank")
    if not entries:
        return [], "no linked literature"
    data = RankRequest.model_validate({"workspace": owner, "project": sha256(project), "query": query,
                                       "studies": entries[:28], "external": False})
    ranked = (await request.app.state.ranks.rank(data))["ranks"]
    semantic_part = {identity: 1 / (60 + number) for identity, number in prior_ranks.items()
                     if matching_semantics and type(number) is int and number > 0}
    ids = sorted(ranked, key=lambda identity: (-ranked[identity]["fused"] - semantic_part.get(identity, 0), identity))
    ranked_sources = [{"source": sources[key], "rank": ranked[key], "previousSemanticRank": prior_ranks.get(key)}
                      for key in ids[:8] if ranked[key]["fused"] > 0 or key in semantic_part]
    method = ("keyword, local concepts and saved semantic ranks for this query" if semantic_part
              else "keyword and local concept retrieval from linked sources")
    return ranked_sources, method


def evidence_paths(view, selected, *, allowed=None):
    candidates = [selected["root"]] if selected["root"] else view.seeds(selected["q"], selected["kind"])
    paths = []
    seen = set()
    for root in candidates[:3]:
        for path in view.pathways(root, selected["depth"], selected["predicate"], allowed):
            identity = tuple(sorted(path["edges"]))
            if identity not in seen:
                paths.append(path)
                seen.add(identity)
    return paths[:12], candidates[:3]


async def from_memory(request, service, report, token, selected):
    owner = report["workspace_hash"]
    with_memory = {**selected, "root": ""}
    output = []
    for snapshot in (await service.store.shared(owner))[:6]:
        version = await service.store.version(owner, snapshot["version_id"])
        if not version or version["deleted"] or version["report_id"] == report["id"] or not version["project_id"]:
            continue
        try:
            await service.science.confirm_project(request, token, version["project_id"])
        except APIError as error:
            if error.status == 404:
                continue
            raise
        view = GraphView(await service.store.graph(owner, version["id"], fresh=True))
        accepted = view.memory_edges(snapshot["data"]["memoryEdges"])
        paths, _ = evidence_paths(view, with_memory, allowed=accepted)
        if paths:
            output.append({"snapshot": snapshot["label"], "reportId": version["report_id"],
                           "versionId": version["id"], "paths": paths[:4]})
        if len(output) >= 3:
            break
    return output


async def research(request, service, report, graph, token, selected, include_memory):
    paths, roots = evidence_paths(graph, selected)
    query = clean(selected["q"], 220)
    if not query and roots:
        query = graph.entity(roots[0])["label"]
    if not query:
        raise APIError(422, "Enter a research question or select an entity.")
    literature, memory = await asyncio.gather(literature_for(request, service, report, query),
                                            from_memory(request, service, report, token, {**selected, "q": query})
                                            if include_memory else asyncio.sleep(0, result=[]))
    records, method = literature
    gaps, formulations = [], []
    for key in roots:
        candidates = [item for item in graph.adjacent[key] if item["review"] == "needs-review" or item["contradicts"]]
        candidate_ids = [item["id"] for item in candidates[:3]]
        proof = [graph.evidence[identity][0] for identity in candidate_ids if graph.evidence[identity]]
        if proof:
            gaps.append({"entity": graph.entity(key), "reason": "This graph contains relationships needing source review or comparison.",
                         "evidence": proof, "edges": candidate_ids})
        established = [item for item in graph.adjacent[key] if item["established"] and not item["contradicts"]]
        only_source = next((edge for edge in established if len({row["source"]["sourceId"] for row in graph.evidence[edge["id"]]
                                                                if row["polarity"] == "supports"}) == 1), None)
        if only_source:
            gaps.append({"entity": graph.entity(key), "reason": "One relationship in this graph has a single supporting source record.",
                         "evidence": graph.evidence[only_source["id"]][:1], "edges": [only_source["id"]]})
        if graph.entities[key]["kind"] == "formulation":
            rows = graph.pathways(key, 1, "contains-excipient")
            formulations.append({"entity": graph.entity(key), "excipients": [path["steps"][0] for path in rows]})
    return {"paths": paths, "literature": records, "rankMethod": method, "memory": memory, "gaps": gaps,
            "formulations": formulations if len(formulations) >= 2 else []}
