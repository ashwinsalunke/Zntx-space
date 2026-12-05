from ..core import APIError
from ..statistics_interpretation import interpret_result
from .model import FIELDS


def checklist(version):
    entry = version["entry"]
    data = entry["data"]
    fields = data["fields"]
    sources = data["links"]
    findings = []

    def mention(label, text, key=None, links=()):
        findings.append({"title": label, "text": text, "recordField": key, "sourceKeys": [source["key"] for source in links]})

    if version["kind"] == "experiment":
        questions = {
            "objective": "State one question and define what would count as an answer.",
            "dependentVariables": "Name the outcome and its original measurement units.",
            "controls": "Record the comparator and explain what it controls for.",
            "replicates": "Record the number and unit of independent replicates.",
            "confounders": "List factors that could explain differences between groups.",
            "expectedData": "Specify the expected columns and units for the source dataset.",
            "proposedStatistics": "Record the planned method and how you will check its assumptions.",
        }
        for key, suggestion in questions.items():
            if not fields.get(key):
                mention("Add " + FIELDS["experiment"][key].lower(), suggestion, key)
        if not data.get("designReview") or data["designReview"].get("decision") != "approve":
            mention("Request an independent design review", "Ask a reviewer to assess whether the recorded plan addresses the objective.")
    papers = [item for item in sources if item["kind"] in {"paper", "reference", "snapshot", "entity"}]
    if papers:
        mention("Check the linked literature", "Compare how the cited records define the outcome, measurements and limitations.",
                links=papers[:6])
    else:
        mention("Link supporting literature", "Save the papers you used to define the question, comparator or expected measurement.")
    datasets = [item for item in sources if item["kind"] in {"dataset", "analysis", "measurement"}]
    if datasets:
        mention("Compare recorded findings", "Open the linked evidence and compare units, study conditions and row selections before interpreting differences.",
                links=datasets[:6])
    if data.get("observations"):
        mention("Trace the report back to observations", "Use the Results section of the report export to locate observation IDs, corrections and revision hashes.")
    if fields.get("interpretation") or fields.get("conclusions"):
        mention("Check the recorded interpretation", "Describe uncertainty and connect the conclusion to supporting results in this revision or a linked analysis.",
                "interpretation" if fields.get("interpretation") else "conclusions", datasets[:6])
    mention("Draft a traceable report", "Link exact experiment versions to a Research report record and export its evidence and analysis settings.")
    comparison = [{"sourceKey": item["key"], "label": item["details"].get("metric") or item["label"],
                   "value": item["details"].get("originalValue", item["details"].get("value")),
                   "unit": item["details"].get("unit"), "dataKind": item["dataKind"],
                   "verification": item["details"].get("verificationStatus"),
                   "conditions": item["details"].get("conditions", [])}
                  for item in datasets if item["kind"] == "measurement"]
    return {"suggestions": findings, "comparison": comparison}


async def interpret(context, version, analysis_key, consent):
    if consent is not True:
        raise APIError(403, "Confirm permission to send aggregate statistics and the analysis method to ScrapeTx AI.")
    data = version["entry"]["data"]
    link = next((item for item in data["links"] if item["kind"] == "analysis" and item["key"] == analysis_key), None)
    if not link:
        raise APIError(404, "Choose a saved analysis linked to this revision.")
    analysis = await context.statistics_record(link["parentId"], "analysis", link["id"])
    result = await interpret_result(context.science.ai, analysis["payload"]["result"])
    return {**result, "sourceKey": link["key"], "analysisId": analysis["id"],
            "revision": version["revision"], "sourceHref": link["href"]}
