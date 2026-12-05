from .model import (
    DATA_KINDS, GraphBuilder, clean, digest, exact_id, finite_number, https, normalized, record_link, valid_pair,
)

ANNOTATION_HEADERS = {"subject_type", "subject", "relation", "object_type", "object"}
READING_CATEGORY = {"measured": "observed", "calculated": "calculated", "predicted": "predicted", "digitized": "proposed"}


def citation(document, location=None, quote="", url=""):
    original = document["result"].get("source") or {}
    return {
        "sourceId": document["id"], "documentId": document["id"], "title": clean(document["title"]),
        "url": https(url) or https(original.get("url")), "licenseUrl": https(original.get("licenseUrl")),
        "location": location or {key: original[key] for key in ("fileId", "fileName", "sha256") if key in original},
        "quote": quote[:720],
    }


def names_and_ids(kind, row, side, document_id):
    provided = row.get(side + "_id", "")
    identity = exact_id(kind, provided) if provided else None
    if provided and not identity:
        return None
    # A structure entry may cover multiple chains and species. It can identify the source record.
    primary = identity if identity and identity[0] != "pdb" else None
    if primary and primary[0] == "record":
        primary = ("record", document_id + ":" + primary[1])
    return {"primary": primary, "identifiers": [identity] if identity and not primary else [],
            "aliases": row.get(side + "_aliases", "").split("|")[:8], "qualifier": row.get(side + "_qualifier", "")}


def add_annotations(graph, document):
    for table in (document["result"].get("tables") or [])[:24]:
        rows = table["rows"]
        if table.get("headerRows") != 1 or not rows or table.get("ambiguous"):
            continue
        headers = [normalized(value).replace(" ", "_") for value in rows[0]]
        if not ANNOTATION_HEADERS <= set(headers) or len(headers) != len(set(headers)):
            continue
        for index, cells in enumerate(rows[1:101], 1):
            row = {key: clean(value, 260) for key, value in zip(headers, cells)}
            if len(row) != len(headers):
                graph.omitted += 1
                continue
            left, right = row["subject_type"].casefold(), row["object_type"].casefold()
            relation = row["relation"].casefold()
            scope = digest(document["id"], table["id"], index)
            found = names_and_ids(left, row, "subject", document["id"])
            other = names_and_ids(right, row, "object", document["id"])
            origin = https(row.get("source_url"))
            category = row.get("category", "").casefold() or "observed"
            polarity = row.get("polarity", "").casefold() or "supports"
            if (found is None or other is None or row.get("source_url") and not origin or category not in DATA_KINDS
                    or polarity not in {"supports", "contradicts"} or relation and not valid_pair(left, relation, right)):
                graph.omitted += 1
                continue
            position = {**table["location"], "table": table["id"], "row": index + 1}
            if index < len(table.get("rowNumbers", [])):
                position["line"] = table["rowNumbers"][index]
            record = citation(document, position, row.get("evidence", ""), origin)
            left_id = graph.add_node(left, row["subject"], scope + "subject", **found,
                                     attributes={"source": {**record, "quote": ""}, "identityTrust": "source-declared"})
            if not relation:
                continue
            right_id = graph.add_node(right, row["object"], scope + "object", **other,
                                      attributes={"source": {**record, "quote": ""}, "identityTrust": "source-declared"})
            if not left_id or not right_id:
                graph.omitted += 1
                continue
            context = {key: row[key] for key in ("condition", "organism", "assay", "value", "unit", "uncertainty") if row.get(key)}
            if not record["quote"]:
                record["quote"] = f"{row['subject']} · {row['relation']} · {row['object']}"
                record["record"] = {key: row[key] for key in ("subject", "relation", "object")}
            graph.add_edge(left_id, relation, right_id, record, polarity=polarity, category=category,
                           method=table.get("method") or "typed-table", status="needs-review", context=context)
        if len(rows) > 101:
            graph.warn("Typed relationship tables were limited to their first 100 data rows.")


def add_reading(graph, anchor, node, reading, document, report):
    proof = reading.get("evidence") or {}
    location = proof.get("location")
    if (not reading.get("id") or not reading.get("metric") or not location
            or not isinstance(location, dict) or reading.get("verificationStatus") == "rejected"):
        return
    value = reading.get("value")
    original = clean(reading.get("originalValue"), 100)
    attributes = {"metric": clean(reading["metric"]), "originalValue": original,
                  "unit": clean(reading.get("unit"), 50), "comparator": clean(reading.get("comparator"), 6),
                  "uncertainty": reading.get("uncertainty"), "conditions": reading.get("conditions") or [],
                  "dataKind": reading.get("dataKind")}
    if finite_number(value):
        attributes["value"] = value
    kind = READING_CATEGORY.get(reading.get("dataKind"), "proposed")
    method = reading.get("method") or "measurement-record"
    status = ("source-matched" if reading.get("verificationStatus") in {"source-matched", "human-verified"}
              and kind in {"observed", "calculated"} else "needs-review")
    evidence = citation(document, location, proof.get("quote") or "")
    evidence.update(reportId=report["id"], measurementId=reading["id"])
    attributes["source"] = {**evidence, "quote": ""}
    label = " ".join(item for item in (attributes["metric"], original, attributes["unit"]) if item)
    measurement = graph.add_node("measurement", label, digest(anchor, reading["id"]), attributes=attributes)
    graph.add_edge(node, "reports-measurement", measurement, evidence, category=kind, method=method,
                   status=status, context={key: attributes[key] for key in ("comparator", "unit", "uncertainty", "conditions")})


def add_document(graph, doc, report):
    data = doc["result"]
    original = data.get("source") or {}
    kind = {"jats": "paper", "csv": "dataset"}.get(data.get("format"), "document")
    if kind == "document" and any(exact_id("paper", f"{name}:{original[name]}") for name in ("doi", "pmid", "pmcid") if original.get(name)):
        kind = "paper"
    identifiers = [exact_id(kind, f"{name}:{original[name]}") for name in ("doi", "pmid", "pmcid") if original.get(name)]
    identifiers = [item for item in identifiers if item]
    source = citation(doc)
    node = graph.add_node(kind, doc["title"], doc["id"], primary=identifiers[0] if identifiers else None,
                          identifiers=identifiers[1:], attributes={"source": source, "identityTrust": "source-record"})
    for reading in (data.get("measurements") or [])[:48]:
        add_reading(graph, doc["id"], node, reading, doc, report)
    if len(data.get("measurements") or []) > 48:
        graph.warn("Document measurement links were limited to the first 48 records per source.")
    if kind == "paper":
        for ref in (data.get("references") or [])[:20]:
            recorded = exact_id("paper", "doi:" + (ref.get("doi") or ""))
            label = clean(ref.get("text") or (recorded[1] if recorded else ""))
            evidence = citation(doc, ref.get("location"), ref.get("text") or "",
                                record_link(*recorded, "paper") if recorded else "")
            cited = graph.add_node("paper", label, digest(doc["id"], ref["id"]), primary=recorded,
                                   attributes={"source": {**evidence, "quote": ""}})
            graph.add_edge(node, "cites", cited, evidence, method="bibliography-record")
    add_annotations(graph, doc)
    return node


def molecule_identifiers(result):
    source = result.get("source") or {}
    identity = exact_id("compound", "inchi:" + (result.get("inchiKey") or ""))
    names = []
    if identity and (source.get("inchiKey") or "").upper() == identity[1]:
        if source.get("provider") == "PubChem" and (cid := exact_id("compound", "pubchem:" + str(source.get("identity", "").removeprefix("CID ")))):
            names.append(cid)
        if chembl := exact_id("compound", "chembl:" + (source.get("chemblId") or "")):
            names.append(chembl)
    return identity, names


def add_molecule(graph, row):
    result = row["result"]
    source = result.get("source") or {}
    identity, names = molecule_identifiers(result)
    graph.add_node("compound", row["title"], row["id"], primary=identity, identifiers=names, validated_crosswalk=bool(identity),
                   attributes={"structureJobId": row["id"], "formula": clean(result.get("formula"), 100),
                               "canonicalSmiles": clean(result.get("canonicalSmiles"), 420), "identityTrust": "rdkit-validated",
                               "source": {"sourceId": row["id"], "title": row["title"], "url": https(source.get("url")),
                                          "provider": clean(source.get("provider")), "record": {"fullInChIKey": identity[1]} if identity else {}}})


def add_statistics(graph, report, analyses, datasets):
    for entry in analyses:
        result = entry["payload"].get("result") or {}
        dataset_id = entry["meta"]["datasetId"]
        dataset = datasets.get(dataset_id)
        if not dataset:
            continue
        original = dataset["meta"]["source"]
        source = {"sourceId": dataset_id, "reportId": report["id"], "title": clean(dataset["meta"]["name"]),
                  "location": {"fileName": clean(original.get("name")), "sha256": clean(original.get("sha256"), 64)}}
        dataset_node = graph.add_node("dataset", source["title"], dataset_id, attributes={"source": source})
        for item in (result.get("metrics") or [])[:12]:
            if not finite_number(item.get("value")):
                continue
            rows = item.get("rows") or (result.get("preprocessing") or {}).get("usedRows", [])
            proof = {**source, "sourceId": entry["id"], "datasetId": dataset_id, "analysisId": entry["id"],
                     "metricId": item["id"], "rowIndexes": rows[:8], "observationCount": len(rows),
                     "record": {key: item[key] for key in ("value", "unit", "interval") if key in item}}
            metric = graph.add_node("statistic", item["label"], digest(entry["id"], item["id"]),
                                    attributes={"source": proof, "method": entry["meta"]["method"], **proof["record"]})
            graph.add_edge(metric, "uses-dataset", dataset_node, proof, category="calculated", method="saved-statistics",
                           context={"unit": item.get("unit") or "", "interval": item.get("interval")})
        if len(result.get("metrics") or []) > 12:
            graph.warn("Statistics links show up to 12 estimates per selected run. Open Statistics for the full result.")


def add_ranked_studies(graph, analysis):
    data = analysis["result"]
    history = {item["studyId"]: item["decision"] for item in data.get("screeningHistory", [])}
    studies = {}
    for study in data.get("studies", [])[:16]:
        if history.get(study["id"]) == "exclude":
            continue
        public = study.get("source") or {}
        doi = exact_id("study", "doi:" + (public.get("doi") or ""))
        sentence = study.get("abstractEvidence") or study.get("evidence") or {}
        source = {"sourceId": public.get("documentId") or study["id"], "url": https(public.get("url")),
                  "title": clean(study.get("title") or public.get("title")),
                  "documentId": public.get("documentId"), "analysisJobId": analysis["id"],
                  "location": sentence.get("location") or {}, "quote": ""}
        studies[study["id"]] = graph.add_node("study", source["title"], digest(analysis["id"], study["id"]), primary=doi,
                                              attributes={"source": source, "text": clean(sentence.get("quote"), 540)})
    for claim in data.get("claims", [])[:24]:
        if not (node := studies.get(claim.get("studyId"))) or not claim.get("statement") or claim.get("status") != "passage-matched":
            continue
        raw = claim.get("evidence") or {}
        statement = clean(claim["statement"], 500)
        source = graph.nodes[node]["attributes"]["source"]
        evidence = {**source, "quote": statement, "location": raw.get("location") or source["location"],
                    "url": https(raw.get("url")) or source["url"]}
        child = graph.add_node("claim", statement, digest(analysis["id"], claim["id"]), attributes={"source": {**evidence, "quote": ""}})
        graph.add_edge(node, "claim-evidence", child, evidence, method="screened-literature-passage",
                       category="proposed", status="needs-review")


def build_graph(report, documents, molecules=(), analyses=(), datasets=None, literature=None):
    graph = GraphBuilder()
    for row in molecules:
        add_molecule(graph, row)
    document_nodes = {row["id"]: (row, add_document(graph, row, report)) for row in documents}
    for reading in (report["result"].get("measurements") or [])[:32]:
        item = document_nodes.get((reading.get("evidence") or {}).get("documentId"))
        if item:
            document, node = item
            add_reading(graph, report["id"], node, reading, document, report)
    add_statistics(graph, report, analyses, datasets or {})
    if literature:
        add_ranked_studies(graph, literature)
    return graph
