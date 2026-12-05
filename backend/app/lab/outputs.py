import asyncio
import base64
import binascii
import io
import json
from collections import defaultdict
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..core import APIError, compact_json, sha256
from ..knowledge_graph.exports import graph_export
from ..knowledge_graph.model import GraphBuilder
from ..knowledge_graph.query import GraphView
from .model import FIELDS, LABELS
from .references import lab_path, source_location

EXPORT_BYTES = 6 * 1024 * 1024
FIELDS_BY_GROUP = {
    "Abstract": ("abstract",),
    "Introduction": ("introduction",),
    "Research objective": ("objective", "purpose", "hypothesis", "gap"),
    "Literature background": ("background",),
    "Materials and methods": ("design", "materials", "methods", "independentVariables", "dependentVariables", "controls",
                              "groups", "replicates", "schedule", "expectedData", "inclusion", "exclusion", "confounders",
                              "conditions", "equipment", "scope", "deviations", "criteria", "proposedStatistics"),
    "Results": ("evaluation", "outcome"),
    "Statistical analysis": (),
    "Discussion": ("discussion", "interpretation"),
    "Limitations": ("limitations",),
    "Conclusion": ("conclusion", "conclusions"),
    "References": (),
    "Appendices and reproducibility": ("appendices", "plannedWork", "identifier", "dosageForm", "batchId", "sampleId",
                                       "chemicalLabel", "supplier", "storage", "expiry", "handling", "dueDate"),
}


async def load_history(context, head, version):
    """Collect a bounded history bundle and its pinned references, with digest checks."""
    history = {}
    pending = [(head["id"], version["revision"], version["digest"], head["kind"], version)]
    while pending:
        identity, revision, digest, kind, record = pending.pop(0)
        key = (identity, revision)
        if key in history:
            if history[key]["digest"] != digest:
                raise APIError(503, "A linked record did not match its saved digest.")
            continue
        if len(history) >= 24:
            raise APIError(413, "This report links more than 24 record revisions. Export smaller groups.")
        record = record or await context.lab.version(context.owner, context.project, identity, revision)
        if not record or record["digest"] != digest:
            raise APIError(503, "A linked record did not match its saved digest.")
        history[key] = {**record, "kind": kind}
        data = record["entry"]["data"]
        for relation in [*data["related"], *([data["protocol"]] if data.get("protocol") else [])]:
            pending.append((relation["id"], relation["revision"], relation["digest"], relation["kind"], None))
    return list(history.values())


def source_marker(identity, revision, digest):
    return f'[{identity[:10]} · v{revision} · SHA-256 {digest[:12]}]'


async def report_analyses(context, history):
    results = {}
    for version in history:
        for ref in version["entry"]["data"]["links"]:
            if ref["kind"] != "analysis" or ref["key"] in results:
                continue
            if len(results) >= 16:
                raise APIError(413, "This report links more than 16 statistical analyses. Export smaller groups.")
            try:
                results[ref["key"]] = await context.statistics_record(ref["parentId"], "analysis", ref["id"])
            except APIError as exc:
                if exc.status != 404:
                    raise
                results[ref["key"]] = None
    return results


def analysis_lines(artifact, marker):
    if not artifact:
        return ["  Linked analysis unavailable at export time."]
    result = artifact["payload"]["result"]
    lines = [f'  Analysis settings: {result["spec"]["method"]}, engine {result["engineVersion"]}, dataset {artifact["meta"]["datasetId"]}.']
    for item in result["metrics"]:
        interval = item.get("interval")
        uncertainty = f' (interval {interval["lower"]} to {interval["upper"]})' if interval else ""
        lines.append(f'  - {item["label"]}: {item["value"]} {item["unit"]}{uncertainty} · estimate {item["id"]} {marker}')
    lines.extend(f'  - Analysis limitation: {warning}' for warning in result.get("warnings", []))
    return lines


def markdown(history, analyses):
    groups = defaultdict(list)
    for version in history:
        record = version["entry"]
        kind, data = version["kind"], record["data"]
        marker = source_marker(version["record_id"], version["revision"], version["digest"])
        for heading, fields in FIELDS_BY_GROUP.items():
            for key in fields:
                if value := data["fields"].get(key):
                    qualifier = " (proposed)" if key in {"hypothesis", "plannedWork", "proposedStatistics"} else ""
                    groups[heading].append(f'- {FIELDS[kind][key]}{qualifier}: {value} {marker}')
        if steps := data.get("steps"):
            groups["Materials and methods"].extend(f'- Recorded protocol step {number}: {step} {marker}'
                                                   for number, step in enumerate(steps, 1))
        if protocol := data.get("protocol"):
            groups["Materials and methods"].append(f'- Pinned protocol: {protocol["title"]} v{protocol["revision"]} ({protocol["digest"]}).')
        if observations := data.get("observations"):
            superseded = {item["corrects"] for item in observations if item.get("corrects")}
            for item in observations:
                label = "Original, amended" if item["id"] in superseded else "Recorded"
                value = f' ({item["value"]} {item["unit"]})' if item["value"] else ""
                provenance = f' Observation {item["id"]}.'
                if item.get("corrects"):
                    provenance += f' Corrects {item["corrects"]}. Reason: {item["reason"]}.'
                groups["Results"].append(f'- {label}: {item["note"]}{value}.{provenance} {marker}')
        if calculation := data.get("calculation"):
            groups["Results"].append(f'- Calculated known mass: {calculation["knownTotalGrams"]} g {marker}')
            for ingredient, computed in zip(data["composition"]["ingredients"], calculation["ingredients"], strict=True):
                fraction = f' ({computed["weightPercent"]} wt.%)' if computed["weightPercent"] is not None else ""
                if ingredient["amount"] and ingredient["unit"]:
                    groups["Results"].append(f'- {ingredient["name"]}: {ingredient["amount"]} {ingredient["unit"]}{fraction} {marker}')
        for source in data["links"]:
            heading = "Statistical analysis" if source["kind"] == "analysis" else "References"
            groups[heading].append(f'- {source["label"]} · {source["kind"]} · {source.get("id") or source.get("url")} {marker}')
            if source["kind"] == "analysis":
                groups[heading].extend(analysis_lines(analyses.get(source["key"]), marker))
            url = source["details"].get("originalSource") or (source["href"] if source["href"].startswith("https://") else "")
            if url:
                groups[heading].append(f'  {url}')
        review = data.get("review")
        label = " · Reviewed" if review and review["decision"] == "approve" else ""
        groups["Appendices and reproducibility"].append(
            f'- {LABELS[kind]}: {record["title"]} · {record["status"].replace("_", " ")}{label} {marker}'
        )
    intro = ["This research-use report contains researcher-entered notes, recorded observations and linked source artifacts.",
             "A record status and an independent review describe the submitted version. Consult the cited records and analysis settings."]
    for heading, content in groups.items():
        if len(content) > 600:
            raise APIError(413, "This report is too large to render. Select a smaller set of records.")
    result = "\n\n".join([*intro, *(f"## {key}\n\n" + "\n".join(groups[key] or ["No material recorded for this section."])
                                   for key in FIELDS_BY_GROUP)])
    if len(result.encode()) > 190_000:
        raise APIError(413, "This report is too large to export in one document.")
    return result


def formatted(data):
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False).encode() + b"\n"


async def original_dataset(context, reference):
    job = await context.job(reference["parentId"], "document")
    asset = reference["details"]
    if not asset["name"].lower().endswith((".csv", ".tsv")) or job["input"].get("pmcid"):
        return None
    path = context.science.runner.directory / "originals" / context.owner / (job["id"] + ".json")

    def read():
        with path.open("rb") as handle:
            raw = handle.read(12 * 1024 * 1024 + 1)
        if len(raw) > 12 * 1024 * 1024:
            raise ValueError
        files = json.loads(raw)
        target = next((file for file in files if file["id"] == asset["id"]), None)
        if not target or target["name"] != asset["name"]:
            raise ValueError
        result = base64.b64decode(target["data"], validate=True)
        if len(result) != asset["size"] or sha256(result) != asset["sha256"]:
            raise ValueError
        return result

    return await asyncio.to_thread(read)


async def bundle(context, history, analyses):
    files = {"report.md": ("# " + history[0]["title"] + "\n\n" + markdown(history, analyses)).encode()}
    size = len(files["report.md"])
    limits = []

    def add(path, data):
        nonlocal size
        if path in files:
            return
        size += len(data)
        if size > EXPORT_BYTES:
            raise APIError(413, "This archive exceeds 6 MiB. Export smaller groups of records and datasets.")
        files[path] = data

    links = {}
    for version in history:
        add(f'records/{version["record_id"]}-v{version["revision"]}.json', formatted(version))
        for source in version["entry"]["data"]["links"]:
            links[source["key"]] = source
    if len(links) > 48:
        raise APIError(413, "This archive links more than 48 source records. Export a smaller group.")
    manifest_links = []

    async def include_dataset(row):
        payload = row["payload"]
        dataset_id = row["id"]
        add(f"datasets/{dataset_id}/processed.json", formatted({"id": dataset_id, "metadata": row["meta"], "rows": payload["rows"],
                                                                 "locators": payload["locators"], "version": payload["version"]}))
        if encoded := payload.get("originalBase64"):
            original = base64.b64decode(encoded, validate=True)
            original_source = row["meta"]["source"]
            if sha256(original) != original_source["sha256"] or original_source["format"] not in {"csv", "tsv"}:
                raise ValueError
            add(f'datasets/{dataset_id}/original.' + original_source["format"], original)

    for ref in links.values():
        kind = ref["kind"]
        manifest_links.append(ref)
        try:
            if kind in {"dataset", "analysis", "file", "digitized"}:
                # Confirm that the recorded identity still matches the original project source.
                await context.resolve({name: ref[name] for name in ("kind", "id", "parentId")})
            if kind == "dataset":
                row = await context.statistics_record(ref["parentId"], kind, ref["id"])
                await include_dataset(row)
            elif kind == "analysis":
                row = analyses.get(ref["key"])
                if not row:
                    raise ValueError
                add(f'analyses/{row["id"]}.json', formatted({"id": row["id"], "metadata": row["meta"], "result": row["payload"]["result"]}))
                dataset = await context.statistics_record(ref["parentId"], "dataset", row["meta"]["datasetId"])
                await include_dataset(dataset)
            elif kind == "file":
                content = await original_dataset(context, ref)
                if content is not None:
                    add(f'originals/{ref["details"]["sha256"]}.' + ref["details"]["name"].rsplit(".", 1)[-1].lower(), content)
            elif kind == "digitized":
                figure = await context.job(ref["parentId"], "figure")
                source = next(item for item in figure["result"]["digitizations"] if str(item["revision"]) == ref["id"])
                if sha256(compact_json(source)) != ref["details"]["digest"]:
                    raise ValueError
                add(f'digitized/{ref["parentId"]}-{ref["id"]}.json', formatted({**source, "evidence": source_location(source["evidence"])}))
        except APIError as exc:
            if exc.status != 404:
                raise
            limits.append({"source": ref["key"], "issue": "Source is unavailable. The original citation remains in the manifest."})
        except (OSError, ValueError, binascii.Error, StopIteration):
            limits.append({"source": ref["key"], "issue": "The original could not be verified. The source link remains in the manifest."})
    files["manifest.json"] = formatted({
        "schemaVersion": 1, "projectId": context.project,
        "recordId": history[0]["record_id"], "revision": history[0]["revision"], "links": manifest_links,
        "omissions": limits, "files": {path: sha256(content) for path, content in files.items()},
        "scope": "Research use. Article PDFs, images and licensed excerpts remain linked to their authorized sources.",
    })

    def pack():
        output = io.BytesIO()
        with ZipFile(output, "w") as zipped:
            for name, data in sorted(files.items()):
                file = ZipInfo(name)
                file.compress_type = ZIP_DEFLATED
                file.external_attr = 0o600 << 16
                zipped.writestr(file, data)
        return output.getvalue()

    return await asyncio.to_thread(pack)


LAB_KINDS = set(LABELS) | {"project", "observation", "paper", "document", "dataset", "measurement",
                          "statistic", "compound", "figure", "claim", "trial", "graph-source"}
LINK_KIND = {
    "paper": "paper", "reference": "paper", "document": "document", "file": "document", "note": "document",
    "measurement": "measurement", "figure": "figure", "digitized": "dataset", "analysis": "statistic",
    "dataset": "dataset", "molecule": "compound", "report": "report", "graph": "graph-source",
    "snapshot": "graph-source", "entity": "compound",
}
PREDICATES = {
    "project-record": ({"project"}, set(LABELS)),
    "related-record": (set(LABELS), set(LABELS)),
    "uses-protocol-version": ({"experiment"}, {"protocol"}),
    "has-observation": ({"experiment"}, {"observation"}),
    "cites-source": (set(LABELS), set(LINK_KIND.values()) | {"trial"}),
    "records-conclusion": ({"experiment", "report"}, {"claim"}),
}


def project_graph(project, name, records):
    builder = GraphBuilder(kinds=LAB_KINDS, relations=PREDICATES)
    root = builder.add_node("project", name or "Research project", project)

    def record_node(kind, title, identity, revision, digest):
        return builder.add_node(kind, title, (identity, revision, digest), qualifier=f"Revision {revision}",
                                attributes={"href": lab_path(project, identity, revision), "digest": digest})

    for row in records:
        entry, data = row["entry"], row["entry"]["data"]
        kind, identity, revision = row["kind"], row["record_id"], row["revision"]
        node = record_node(kind, entry["title"], identity, revision, row["digest"])
        source = {"sourceId": row["digest"], "location": {"sha256": row["digest"], "revision": revision},
                  "title": entry["title"], "href": lab_path(project, identity, revision)}
        review = data.get("review", {}).get("decision") or "unreviewed"
        status = "source-matched" if review == "approve" else "needs-review"
        category = "proposed" if kind in {"experiment", "protocol", "plan", "formulation"} and entry["status"] in {"draft", "under_review"} else "observed"
        meta = {"reviewDecision": review, "recordStatus": entry["status"]}
        builder.add_edge(root, "project-record", node, source, category=category, status=status, context=meta)
        references = [*(data["related"]), *([data["protocol"]] if data.get("protocol") else [])]
        for reference in references:
            related = record_node(reference["kind"], reference["title"], reference["id"], reference["revision"], reference["digest"])
            predicate = "uses-protocol-version" if reference["kind"] == "protocol" and kind == "experiment" else "related-record"
            builder.add_edge(node, predicate, related, source, category=category, status=status,
                             context={**meta, "linkedRevision": reference["revision"], "linkedDigest": reference["digest"]})
        for ref in data["links"]:
            source_kind = LINK_KIND[ref["kind"]]
            if ref["kind"] == "entity" and ref["details"].get("entityKind") in {"paper", "trial"}:
                source_kind = ref["details"]["entityKind"]
            item = builder.add_node(source_kind, ref["label"], ref["key"], attributes={"href": ref["href"], "link": ref})
            relation_source = {**source, "attachment": ref}
            builder.add_edge(node, "cites-source", item, relation_source, category=category, status=status,
                             context={**meta, "sourceDataKind": ref["dataKind"]})
        for observation in data.get("observations", [])[:24]:
            item = builder.add_node("observation", "Observation " + observation["id"][:10], observation["id"],
                                    attributes={"href": source["href"], "observationId": observation["id"]})
            builder.add_edge(node, "has-observation", item, {**source, "observationId": observation["id"]}, status=status,
                             context={**meta, "dataKind": "observed", "corrects": observation.get("corrects")})
        builder.omitted += max(0, len(data.get("observations", [])) - 24)
        if data["fields"].get("conclusion") or data["fields"].get("conclusions"):
            item = builder.add_node("claim", "Researcher conclusion", (identity, revision, "conclusion"),
                                    attributes={"href": source["href"]})
            builder.add_edge(node, "records-conclusion", item, source, category="proposed", status="needs-review", context=meta)
    return GraphView(builder.data()), root, builder.omitted


def export_graph(view, project, revision_key, omitted):
    return graph_export(view, {"projectId": project, "scope": "private laboratory", "schemaVersion": 1,
                               "omitted": omitted}, revision_key)
