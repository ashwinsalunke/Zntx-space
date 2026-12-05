import base64
import binascii
import csv
import io
import math
from pathlib import PurePath

from .core import APIError, compact_json, sha256
from .jobs import field

MAX_BYTES = 512 * 1024
MAX_ROWS = 5000
MAX_COLS = 24
MAX_CELLS = 80_000
EXTRACTED_HEADERS = ["label", "metric", "value", "unit", "conditions", "verification"]


def text_table(content, delimiter):
    try:
        source = content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(source, newline=""), delimiter=delimiter, strict=True)
        header = [value.strip() for value in next(reader, [])]
        if not 1 <= len(header) <= MAX_COLS or any(not name or len(name) > 100 for name in header):
            raise APIError(422, "Use a header with up to 24 nonempty column names.")
        if len({name.casefold() for name in header}) != len(header):
            raise APIError(422, "Column names must be unique.")
        rows, locations = [], []
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not values:
                continue
            if len(values) != len(header):
                raise APIError(422, f"Line {line} has a different number of fields from the header.")
            if len(rows) >= MAX_ROWS or (len(rows) + 1) * len(header) > MAX_CELLS:
                raise APIError(413, "Choose up to 5,000 rows and 80,000 cells.")
            if any(len(value) > 2000 for value in values):
                raise APIError(422, f"A field on line {line} is longer than 2,000 characters.")
            rows.append(values)
            locations.append({"line": line})
        if not rows:
            raise APIError(422, "The dataset needs at least one data row.")
        if "\x00" in source:
            raise APIError(422, "The dataset must be UTF-8 text.")
        return header, rows, locations
    except (UnicodeError, csv.Error) as exc:
        raise APIError(422, "Use well-formed UTF-8 CSV or TSV text.") from exc


def uploaded_dataset(data):
    if data.get("authorized") is not True:
        raise APIError(403, "Confirm permission to store and analyze this file.")
    name = field(data.get("name"), 160)
    fmt = PurePath(name).suffix.lower()
    if not name.isprintable() or "/" in name or "\\" in name or fmt not in {".csv", ".tsv"}:
        raise APIError(422, "Choose a CSV or TSV file with a plain file name.")
    encoded = data.get("data")
    if not isinstance(encoded, str) or len(encoded) > (MAX_BYTES + 2) // 3 * 4:
        raise APIError(413, "Choose a UTF-8 CSV or TSV file of up to 512 KiB.")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise APIError(422, "The dataset file could not be decoded.") from exc
    if not 0 < len(content) <= MAX_BYTES:
        raise APIError(413, "Choose a nonempty file of up to 512 KiB.")
    headers, rows, locators = text_table(content, "\t" if fmt == ".tsv" else ",")
    digest = sha256(content)
    source = {"kind": "upload", "name": name, "sha256": digest, "format": fmt[1:]}
    return dataset(source, headers, rows, locators, original=base64.b64encode(content).decode())


def report_dataset(document):
    result = document["result"]
    rows, locators = [], []
    for reading in result.get("measurements", []):
        evidence = reading.get("evidence")
        value, unit = reading.get("value"), reading.get("unit")
        if (reading.get("dataKind") != "measured" or reading.get("comparator", "=") != "="
                or reading.get("verificationStatus") not in {"source-matched", "human-verified"}
                or type(value) not in (int, float) or not math.isfinite(value)
                or not unit or not isinstance(evidence, dict) or not evidence.get("location")):
            continue
        conditions = "; ".join(f"{condition.get('name', '')} {condition.get('value', '')} {condition.get('unit', '')}".strip()
                               for condition in reading.get("conditions", []) if isinstance(condition, dict))
        rows.append([reading.get("label") or "", reading["metric"], str(value), unit, conditions, reading["verificationStatus"]])
        locators.append({"documentId": document["id"], "measurementId": reading["id"],
                         "location": evidence["location"], "quote": evidence.get("quote", "")[:500]})
    if not rows:
        raise APIError(422, "This source has no exact, source-matched measured values.")
    digest = sha256(compact_json([EXTRACTED_HEADERS, rows, locators]))
    source = {"kind": "document", "name": document["title"], "documentId": document["id"], "sha256": digest}
    return dataset(source, EXTRACTED_HEADERS, rows, locators)


def dataset(source, headers, rows, locators, *, original=None):
    identity = sha256(compact_json([1, source]))
    return identity, {"name": source["name"], "source": source, "headers": headers, "rowCount": len(rows)}, {
        "version": 1, "rows": rows, "locators": locators, **({"originalBase64": original} if original else {}),
    }
