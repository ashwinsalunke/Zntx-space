"""Compare local extraction against small, manually labeled fixtures."""

from hashlib import sha256
import json
from statistics import median
from time import perf_counter

from scrapetx_science.extract import extract_bundle
from tests.test_processing import FIXTURES, file, pdf_fixture


def examples():
    # Locations and values were transcribed from the on-disk fixtures and
    # from the rendered two-row PDF. Blank cells have no normalized reading.
    return [
        ("optical-standards.xml", (FIXTURES / "optical-standards.xml").read_bytes(), [
            ("Standard A", "0.24", .24, "AU", "=", {"anchor": "t1", "row": 2, "column": 3}),
            ("Standard B", "0.53", .53, "AU", "=", {"anchor": "t1", "row": 3, "column": 3}),
            ("Standard C", "<0.05", .05, "AU", "<", {"anchor": "t1", "row": 4, "column": 3}),
            ("Standard D", "0.47", .47, None, "=", {"anchor": "t1", "row": 5, "column": 3}),
        ]),
        ("calibration.csv", (FIXTURES / "calibration.csv").read_bytes(), [
            ("Control A", "61", 61, "%", "=", {"line": 2, "column": 3}),
            ("Control B", "73", 73, "%", "=", {"line": 3, "column": 3}),
            ("Control C", "71", 71, "%", "=", {"line": 4, "column": 3}),
            ("Control D", "63", 63, "%", "=", {"line": 5, "column": 3}),
        ]),
        ("measurement-edge-cases.tsv", (FIXTURES / "measurement-edge-cases.tsv").read_bytes(), [
            ("Standard A", "2.5e1", 25, "µg/mL", "=", {"line": 2, "column": 3}),
            ("Standard B", "< 5", 5, "µg/mL", "<", {"line": 3, "column": 3}),
            ("Standard C", "—", None, "µg/mL", None, {"line": 4, "column": 3}),
            ("Standard D", "1e-900", None, "µg/mL", None, {"line": 5, "column": 3}),
            ("Standard E", "0.0", 0, "µg/mL", "=", {"line": 6, "column": 3}),
            ("Standard F", "−0.05", -.05, "µg/mL", "=", {"line": 7, "column": 3}),
        ]),
        ("layout-fixture.pdf", pdf_fixture(), [
            ("A", "15.2", 15.2, "mg", "=", {"page": 1, "row": 2, "column": 2}),
            ("B", "16.1", 16.1, "mg", "=", {"page": 1, "row": 3, "column": 2}),
        ]),
    ]


def run_benchmark(repeats=3):
    measurements = {"expected": 0, "emitted": 0, "matched": 0, "numericMatched": 0, "locatorMatched": 0,
                    "missingExpected": 1, "missingHandled": 0}
    timing = {}
    for name, raw, truth in examples():
        payload = {"files": [file(name, raw)]}
        elapsed = []
        for _ in range(repeats):
            start = perf_counter()
            output = extract_bundle(payload)
            elapsed.append((perf_counter() - start) * 1000)
        timing[name] = round(median(elapsed), 2)
        rows = {row["label"]: row for row in output["measurements"]}
        measurements["emitted"] += len(output["measurements"])
        for label, lexeme, value, unit, comparator, location in truth:
            measurements["expected"] += 1
            if value is None or unit is None:
                measurements["missingExpected"] += 1
            row = rows.get(label)
            if not row:
                continue
            matches = row["originalValue"] == lexeme and row["unit"] == unit and row["comparator"] == comparator
            measurements["matched"] += int(matches)
            measurements["numericMatched"] += int(matches and row["value"] == value)
            evidence = row["evidence"]
            actual = evidence["location"]
            matches_locator = actual["fileName"] == name and actual["sha256"] == sha256(raw).hexdigest()
            measurements["locatorMatched"] += int(matches_locator and all(actual.get(k) == v for k, v in location.items())
                                                   and lexeme in evidence["quote"])
            if value is None or unit is None:
                measurements["missingHandled"] += int(row["verificationStatus"] == "needs-review" and row["value"] == value
                                                        and row["unit"] == unit)
        if name.endswith(".tsv"):
            measurements["missingHandled"] += int("Blank" not in rows and output["tables"][0]["rows"][-1][2] == "")
    return {
        **measurements,
        "precision": round(measurements["matched"] / max(1, measurements["emitted"]), 3),
        "recall": round(measurements["matched"] / measurements["expected"], 3),
        "medianLocalParserMs": timing,
        "externalProviderCalls": 0,
        "externalProviderCostUSD": 0,
        "scope": "Hand-labeled synthetic documents. Parser timing excludes network and process startup.",
    }


if __name__ == "__main__":
    result = run_benchmark()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if (result["precision"] != 1 or result["recall"] != 1 or result["locatorMatched"] != result["expected"]
            or result["numericMatched"] != result["expected"] or result["missingHandled"] != result["missingExpected"]):
        raise SystemExit(1)
