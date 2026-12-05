import csv
import io
import json
from urllib.parse import urlsplit

from ..statistics_exports import safe_cell

LICENSE_PATHS = {"/licenses/by/4.0/", "/licenses/by/3.0/", "/publicdomain/zero/1.0/"}


def redistributable(value):
    path = urlsplit(value or "")
    return path.hostname == "creativecommons.org" and path.path.rstrip("/") + "/" in LICENSE_PATHS


def public_value(value):
    if isinstance(value, list):
        return [public_value(item) for item in value]
    if isinstance(value, dict):
        allowed = redistributable(value.get("licenseUrl")) if "quote" in value else False
        excluded = {"text"} if allowed else {"text", "quote"}
        if not allowed and isinstance(value.get("record"), dict) and "subject" in value["record"] and "object" in value["record"]:
            excluded.add("record")
        return {key: public_value(item) for key, item in value.items()
                if key not in excluded}
    return value


def graph_export(view, meta, graph_id, selection=None):
    edges = selection["edges"] if selection is not None else sorted(view.edges)
    entities = selection["nodes"] if selection is not None else sorted(view.entities)
    decisions = selection.get("decisions", {}) if selection is not None else {}
    nodes = []
    for key in entities:
        node = view.entity(key, detail=True)
        if node["kind"] == "claim" and not redistributable(node["attributes"].get("source", {}).get("licenseUrl")):
            node["label"] = "Claim " + node["id"][:10]
            node["names"] = [name for name in node["names"] if name["namespace"] != "alias"]
        nodes.append(node)
    return public_value({"versionId": graph_id, **meta, "selection": selection,
                         "nodes": nodes,
                         "relationships": [{**view.edges[key], **decisions.get(key, {}), "evidence": view.evidence[key]} for key in edges]})


def graph_csv(graph):
    labels = {row["id"]: row["label"] for row in graph["nodes"]}
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["subject_id", "subject", "relationship", "object_id", "object", "review",
                     "polarity", "data_kind", "extraction_method", "source_id", "source", "source_url",
                     "file_sha256", "file", "page", "row", "license", "context_json", "permitted_excerpt"])
    for edge in graph["relationships"]:
        for found in edge["evidence"]:
            evidence = found["source"]
            where = evidence.get("location") or {}
            writer.writerow([safe_cell(value) for value in (
                edge["subject"], labels[edge["subject"]], edge["predicate"], edge["object"], labels[edge["object"]],
                edge["review"], found["polarity"], found["category"], found["method"], evidence["sourceId"],
                evidence.get("title"), evidence.get("url"), where.get("sha256"), where.get("fileName"),
                where.get("page"), where.get("line") or where.get("row"), evidence.get("licenseUrl"),
                json.dumps(found["context"], ensure_ascii=False, sort_keys=True), evidence.get("quote"),
            )])
    return output.getvalue()
