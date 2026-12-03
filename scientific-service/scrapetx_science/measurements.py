import math
import re

from .limits import MAX_MEASUREMENTS, clean

NUMBER = r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+−-]?\d+)?"
SCALAR = re.compile(rf"^(?P<op><=|>=|[≤≥<>~=≈])?\s*(?P<num>{NUMBER})(?:\s*(?:±|\+/-)\s*(?P<error>{NUMBER}))?$")
KINDS = {"measured", "calculated", "predicted", "digitized"}
ERROR_KINDS = {"sd", "se", "sem", "ci", "range", "unspecified"}
UNIT = re.compile(
    r"^(?:%|°[CF]|K|pH|[µμumnpk]?(?:g|L|l|m|M|mol|s|Pa|Hz|J|W|U)|"
    r"min|h|d|days?|hours?|mmHg|bpm|rpm|CFU)(?:[²³]|\^[+-]?\d+)?"
    r"(?:\s*[/·]\s*(?:[µμumnpk]?(?:g|L|l|m|M|mol|s|Pa|Hz|J|W|U)|min|h|d|kg|CFU)(?:[²³]|\^[+-]?\d+)?)?$"
)
WIDE_HEADER = re.compile(r"^(.+?)\s*[\[(]([^\]\)]+)[\])]$")


def numeric(raw):
    if not re.fullmatch(NUMBER, raw):
        return None
    value = float(raw.replace("−", "-"))
    if value == 0 and re.search(r"[1-9]", re.split("[eE]", raw, maxsplit=1)[0]):
        return None
    return value if math.isfinite(value) else None


def reported_value(raw, columns=None):
    columns = columns or {}
    matched = SCALAR.fullmatch(raw)
    if not matched or numeric(matched["num"]) is None:
        return None, None, None, ["The value is not an unambiguous scalar."]
    uncertainty = None
    reasons = []
    error_kind = columns.get("uncertainty_type", "").lower()
    if error_kind not in ERROR_KINDS:
        error_kind = "unspecified"
    lower, upper = columns.get("lower", ""), columns.get("upper", "")
    error = matched["error"] or columns.get("uncertainty", "")
    value = numeric(matched["num"])
    if lower or upper:
        lo, hi = numeric(lower), numeric(upper)
        uncertainty = {"kind": error_kind, "raw": f"[{lower}, {upper}]", "lower": lo, "upper": hi}
        if lo is None or hi is None or lo > value or hi < value or error:
            reasons.append("The reported bounds or uncertainty entries need review.")
    elif error:
        magnitude = numeric(error)
        uncertainty = {"kind": error_kind, "raw": error, "value": magnitude}
        if magnitude is None or magnitude < 0:
            reasons.append("The uncertainty value needs review.")
    if uncertainty and error_kind == "unspecified":
        reasons.append("The source does not identify the uncertainty type.")
    if uncertainty and columns.get("confidence_level"):
        uncertainty["confidenceLevel"] = columns["confidence_level"]
    return value, matched["op"] or "=", uncertainty, reasons


def extract_measurements(tables):
    result = []
    truncated = False
    for table in tables:
        rows = table["rows"]
        header_count = table["headerRows"]
        if header_count != 1 or len(rows) < 2:
            continue
        headers = rows[0]
        names = [s.lower().strip() for s in headers]
        long_format = names.count("metric") == names.count("value") == 1
        if long_format and len(set(n for n in names if n)) != len([n for n in names if n]):
            continue
        wide = [
            (i, match[1].strip(), match[2].strip())
            for i, header in enumerate(headers)
            if i > 0 and (match := WIDE_HEADER.fullmatch(header)) and UNIT.fullmatch(match[2].strip())
        ]
        if not long_format and not wide:
            continue
        for row_index, row in enumerate(rows[1:], start=1):
            def cell(index):
                return row[index] if index < len(row) else ""

            fields = {name: cell(i) for i, name in enumerate(names) if name} if long_format else {}
            conditions = [
                {"name": headers[i].split(":", 1)[1].strip(), "value": cell(i)}
                for i, name in enumerate(names)
                if name.startswith("condition:") and headers[i].split(":", 1)[1].strip() and cell(i)
            ]
            # Without a long-form schema, retain extra descriptive columns as conditions.
            if wide and not long_format:
                excluded = {0, *(i for i, _, _ in wide), *(i for i, name in enumerate(names) if name in {"kind", "data_kind"} or name.startswith("condition:"))}
                conditions.extend({"name": value, "value": cell(i)} for i, value in enumerate(headers) if i not in excluded and value and cell(i))
            entries = [(names.index("value"), fields["metric"], fields.get("unit", ""))] if long_format else wide
            kind = fields.get("kind") or fields.get("data_kind") or ""
            if not kind and not long_format:
                kind = next((cell(i) for i, name in enumerate(names) if name in {"kind", "data_kind"}), "")
            for col, metric, unit in entries:
                raw = clean(cell(col))
                if not raw or not metric:
                    continue
                if len(result) >= MAX_MEASUREMENTS:
                    return result, True
                value, comparison, uncertainty, reasons = reported_value(raw, fields)
                if not unit:
                    reasons.append("No original unit was identified.")
                if table["method"] == "pdf-table":
                    reasons.append("PDF cell boundaries and headers require inspection.")
                if table.get("ambiguous"):
                    reasons.append("The table has merged, clipped or irregular cells.")
                location = {**table["location"], "table": table["id"], "row": row_index + 1, "column": col + 1}
                if table.get("rowNumbers"):
                    location["line"] = table["rowNumbers"][row_index]
                if table.get("cellBoxes") and table["cellBoxes"][row_index][col]:
                    location["bbox"] = table["cellBoxes"][row_index][col]
                quote = "\n".join((" | ".join(headers), " | ".join(row)))
                result.append({
                    "id": f'{table["id"]}-r{row_index + 1}-c{col + 1}',
                    "metric": metric,
                    "label": (fields.get("label") or fields.get("sample") or f"Row {row_index + 1}") if long_format else (row[0] or f"Row {row_index + 1}"),
                    "originalValue": raw,
                    "value": value,
                    "comparator": comparison,
                    "unit": unit or None,
                    "uncertainty": uncertainty,
                    "conditions": conditions[:20],
                    "dataKind": kind.lower() if kind.lower() in KINDS else "unspecified",
                    "method": table["method"],
                    "verificationStatus": "needs-review" if reasons else "source-matched",
                    "reviewReasons": reasons,
                    "evidence": {"location": location, "quote": quote},
                })
    return result, truncated
