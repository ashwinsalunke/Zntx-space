import csv
import math
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from scrapetx_science.app import create_app
from scrapetx_science.limits import ScienceError
from scrapetx_science.statistics_engine import analyze

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "scientific" / "statistics"
KEY = "s" * 48


def packet(method, headers, rows, columns, *, units=None, options=None, filters=None, missing="error"):
    return {"headers": headers, "rows": [[str(cell) for cell in row] for row in rows], "sourceKind": "upload", "spec": {
        "method": method, "columns": columns, "units": units or {}, "options": options or {},
        "filters": filters or [], "missing": missing,
    }}


def file_packet(method, filename, columns, **options):
    with (FIXTURES / filename).open(newline="") as source:
        headers, *rows = list(csv.reader(source))
    return packet(method, headers, rows, columns, **options)


def values(output):
    return {item["id"]: item["value"] for item in output["metrics"]}


class StatisticsNumbers(unittest.TestCase):
    def test_descriptive_quantiles_variance_and_traceable_missing_rows(self):
        original = packet("descriptive", ["value", "run"], [(1, "a"), (2, "a"), ("NA", "a"), (3, "a"), (4, "a"),
                                                           (5, "a"), (100, "b")], {"y": "value"},
                          filters=[{"column": "run", "value": "a"}], missing="drop")
        out = analyze(original)
        self.assertEqual(values(out)["g1-mean"], 3)
        self.assertEqual(values(out)["g1-q1"], 2)
        self.assertEqual(values(out)["g1-q3"], 4)
        self.assertAlmostEqual(values(out)["g1-sd"], math.sqrt(2.5))
        self.assertEqual(out["preprocessing"]["missingRows"], [2])
        self.assertEqual(out["preprocessing"]["usedRows"], [0, 1, 3, 4, 5])
        self.assertEqual(out["preprocessing"]["filteredRows"], 1)
        original["spec"]["missing"] = "error"
        with self.assertRaisesRegex(ScienceError, "missing"):
            analyze(original)

    def test_rejects_mixed_units_nonnumeric_and_bad_field_mapping(self):
        wrong = packet("descriptive", ["value", "unit"], [(1, "mg"), (2, "g")], {"y": "value"})
        with self.assertRaisesRegex(ScienceError, "one unit"):
            analyze(wrong)
        with self.assertRaisesRegex(ScienceError, "nonnumeric"):
            analyze(packet("descriptive", ["value"], [("1,5",)], {"y": "value"}))
        with self.assertRaisesRegex(ScienceError, "distinct"):
            analyze(packet("ols", ["value"], [(1,)], {"x": "value", "y": "value"}))

    def test_report_observations_must_match_metric_condition_and_unit(self):
        supplied = packet("descriptive", ["metric", "value", "conditions", "unit"],
                          [("Transmission", 61, "450 nm", "%"), ("Transmission", 73, "450 nm", "%"),
                           ("Transmission", 90, "500 nm", "%"), ("Absorbance", .4, "450 nm", "AU")], {"y": "value"})
        supplied["sourceKind"] = "document"
        with self.assertRaisesRegex(ScienceError, "one metric and one study condition"):
            analyze(supplied)
        supplied["spec"]["filters"] = [{"column": "metric", "value": "Transmission"},
                                       {"column": "conditions", "value": "450 nm"}]
        output = analyze(supplied)
        self.assertEqual(output["preprocessing"]["usedRows"], [0, 1])
        self.assertEqual(values(output)["g1-mean"], 67)
        self.assertEqual(next(metric["unit"] for metric in output["metrics"] if metric["id"] == "g1-mean"), "%")

    def test_independent_paired_and_one_sample_tests(self):
        welch = analyze(packet("welch", ["value", "group"], [(1, "A"), (2, "A"), (3, "A"), (4, "B"), (5, "B"), (6, "B")],
                               {"y": "value", "group": "group"}))
        self.assertAlmostEqual(values(welch)["t"], -3 / math.sqrt(2 / 3))
        self.assertEqual(values(welch)["df"], 4)
        self.assertAlmostEqual(values(welch)["p"], .021311641128756727)
        paired = analyze(packet("paired-t", ["a", "b"], [(1, 2), (3, 4), (4, 6)], {"x": "a", "y": "b"}))
        self.assertAlmostEqual(values(paired)["t"], 4)
        self.assertAlmostEqual(values(paired)["mean-difference"], 4 / 3)
        one = analyze(packet("one-sample-t", ["value"], [(1,), (2,), (3,)], {"y": "value"}, options={"reference": 1}))
        self.assertAlmostEqual(values(one)["t"], math.sqrt(3))
        ci = one["metrics"][0]["interval"]
        self.assertAlmostEqual((ci["lower"] + ci["upper"]) / 2, values(one)["mean-difference"])

    def test_anova_and_linear_regression(self):
        grouped = [(value, group) for group, start in (("A", 1), ("B", 3), ("C", 5)) for value in range(start, start + 3)]
        out = analyze(packet("anova", ["value", "group"], grouped, {"y": "value", "group": "group"}))
        self.assertAlmostEqual(values(out)["f"], 12)
        self.assertAlmostEqual(values(out)["eta"], .8)
        ols = analyze(packet("ols", ["x", "y"], list(enumerate([1, 4, 4, 7, 9])), {"x": "x", "y": "y"}))
        self.assertAlmostEqual(values(ols)["slope"], 1.9)
        self.assertAlmostEqual(values(ols)["intercept"], 1.2)
        self.assertAlmostEqual(values(ols)["rmse"], math.sqrt(1.9 / 5))
        self.assertTrue(ols["chart"]["lines"][0]["points"][0]["lower"] < 1.2)

    def test_dissolution_models_recover_known_rate_and_exponent(self):
        rows = [(x, 10 * math.sqrt(x)) for x in (0, 1, 4, 9, 16)]
        output = analyze(packet("dissolution", ["time", "release"], rows, {"x": "time", "y": "release"},
                                units={"x": "h", "y": "%"}))
        self.assertAlmostEqual(values(output)["higuchi-rate"], 10)
        self.assertAlmostEqual(values(output)["peppas-rate"], .5)
        self.assertAlmostEqual(values(output)["peppas-k"], .1)
        first = analyze(packet("dissolution", ["time", "release"], [(x, -100 * math.expm1(-.2 * x)) for x in range(5)],
                               {"x": "time", "y": "release"}, units={"x": "min", "y": "%"}))
        self.assertAlmostEqual(values(first)["first-order-rate"], .2)

    def test_calibration_prediction_is_limited_to_observed_standards(self):
        base = file_packet("calibration", "profiles.csv", {"x": "time", "y": "signal"},
                           units={"x": "mg/L", "y": "AU"}, options={"unknownSignal": 6})
        output = analyze(base)
        self.assertAlmostEqual(values(output)["slope"], 2)
        self.assertAlmostEqual(values(output)["intercept"], 1)
        self.assertAlmostEqual(values(output)["inverse"], 2.5)
        base["spec"]["options"]["unknownSignal"] = 100
        self.assertNotIn("inverse", values(analyze(base)))

    def test_stability_keeps_exact_limits_and_flags_monitored_rows(self):
        base = file_packet("stability", "profiles.csv", {"x": "time", "y": "stability"},
                           units={"x": "d", "y": "%"}, options={"lowerLimit": 96})
        output = analyze(base)
        self.assertAlmostEqual(values(output)["slope"], -3)
        self.assertEqual(output["details"]["outsideRows"], [4])
        self.assertEqual(values(output)["outside"], 1)
        for row in base["rows"]:
            row[-1] = "99"
        self.assertEqual(values(analyze(base))["slope"], 0)

    def test_noncompartmental_exposure_and_terminal_fit(self):
        base = file_packet("pharmacokinetics", "profiles.csv", {"x": "time", "y": "concentration"},
                           units={"x": "h", "y": "mg/L"})
        output = analyze(base)
        self.assertEqual(values(output)["cmax"], 16)
        self.assertEqual(values(output)["auc-observed"], 22.5)
        self.assertAlmostEqual(values(output)["half-life"], 1)
        self.assertAlmostEqual(values(output)["auc-infinity"], 22.5 + 1 / math.log(2))
        base["rows"][-1][2] = "0"
        self.assertNotIn("half-life", values(analyze(base)))

    def test_reviewed_pool_and_rejection_of_incompatible_or_overlapping_studies(self):
        roles = ["study", "cohort", "outcome", "context", "measure", "effect", "se", "source", "decision", "reason", "risk"]
        base = file_packet("meta-analysis", "screened-studies.csv", {name: name for name in roles},
                           units={"y": "AU"}, options={"reviewed": True, "model": "fixed"})
        pooled = analyze(base)
        self.assertEqual(values(pooled)["pooled"], 2)
        self.assertEqual(values(pooled)["q"], 2)
        self.assertAlmostEqual(values(pooled)["q-p"], math.exp(-1))
        self.assertEqual(pooled["preprocessing"]["usedRows"], [0, 1, 2])
        self.assertEqual(pooled["details"]["screening"][-1]["decision"], "exclude")
        base["spec"]["options"]["model"] = "random"
        random = analyze(base)["metrics"][0]
        self.assertAlmostEqual(random["interval"]["upper"], 2 + 4.302652729696142 / math.sqrt(3))
        base["rows"][1][1] = "A"
        with self.assertRaisesRegex(ScienceError, "independent cohort"):
            analyze(base)
        base["rows"][1][1], base["rows"][1][2] = "B", "Other outcome"
        with self.assertRaisesRegex(ScienceError, "common outcome"):
            analyze(base)

    def test_reviewed_ratio_pool_preserves_scale_and_rejects_duplicate_source_fragments(self):
        roles = ["study", "cohort", "outcome", "context", "measure", "effect", "se", "source", "decision", "reason", "risk"]
        base = packet("meta-analysis", roles, [
            ("Trial A", "A", "Optical response", "Protocol X", "logRR", 0, .2, "https://example.org/a", "include", "Matched", "low"),
            ("Trial B", "B", "Optical response", "Protocol X", "logRR", math.log(4), .2, "https://example.org/b", "include", "Matched", "low"),
        ], {name: name for name in roles}, options={"reviewed": True})
        output = analyze(base)
        self.assertAlmostEqual(values(output)["pooled"], 2)
        self.assertTrue(output["chart"]["logX"])
        self.assertEqual(output["chart"]["reference"], 1)
        self.assertEqual([point["row"] for point in output["chart"]["points"][:-1]], [0, 1])
        base["rows"][1][7] = "https://example.org/a#table-2"
        with self.assertRaisesRegex(ScienceError, "one included estimate per study source"):
            analyze(base)

    def test_private_http_is_authenticated_and_runs_the_isolated_statistics_worker(self):
        with TestClient(create_app(KEY)) as client:
            body = packet("descriptive", ["value"], [(1,), (4,), (7,)], {"y": "value"})
            self.assertEqual(client.post("/v1/statistics", json=body).status_code, 401)
            response = client.post("/v1/statistics", headers={"Authorization": "Bearer " + KEY}, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(values(response.json())["g1-mean"], 4)
