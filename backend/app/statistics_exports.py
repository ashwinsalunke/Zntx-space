import base64
import csv
import io
import json
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .core import sha256

SPREADSHEET_PREFIX = re.compile(r"^[\s\ufeff]*[=+\-@＝＋－＠\t\r\n]")

def formatted(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def safe_cell(value):
    if isinstance(value, str) and SPREADSHEET_PREFIX.match(value):
        return "'" + value
    return value


def export_statistics(report_id, analysis, dataset):
    data, computation = dataset["payload"], analysis["payload"]["result"]
    manifest = {
        "exportVersion": 1, "reportId": report_id, "analysisId": analysis["id"], "datasetId": dataset["id"],
        "datasetDigest": dataset["meta"]["source"]["sha256"], "createdAt": analysis["created_at"],
        "engineVersion": computation["engineVersion"], "libraries": computation["libraries"],
        "spec": computation["spec"],
    }
    files = {
        "dataset.json": formatted({"source": dataset["meta"]["source"], "headers": dataset["meta"]["headers"],
                                   "rows": data["rows"], "locators": data["locators"]}),
        "analysis.json": formatted(computation),
    }
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["metric_id", "label", "estimate", "unit", "interval_low", "interval_high", "confidence_level", "evidence_indices"])
    for item in computation["metrics"]:
        interval = item.get("interval") or {}
        writer.writerow([safe_cell(item["id"]), safe_cell(item["label"]), item["value"], safe_cell(item["unit"]),
                         interval.get("lower"), interval.get("upper"), interval.get("level"),
                         " ".join(map(str, item.get("rows", computation["preprocessing"]["usedRows"])))])
    files["results.csv"] = output.getvalue().encode("utf-8")
    if data.get("originalBase64"):
        files["original-source.txt"] = base64.b64decode(data["originalBase64"])
    manifest["files"] = {path: sha256(content) for path, content in files.items()}
    files["manifest.json"] = formatted(manifest)
    archive = io.BytesIO()
    with ZipFile(archive, "w") as output_zip:
        for name in sorted(files):
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            output_zip.writestr(entry, files[name])
    return archive.getvalue()
