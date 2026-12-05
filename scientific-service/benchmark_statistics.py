"""Verify deterministic statistics with reference values and measure local latency."""
import csv
import json
import math
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

from scrapetx_science.statistics_engine import analyze

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scientific" / "statistics"


def packet(method, headers, rows, columns, **spec):
    return {"headers": headers, "rows": [[str(cell) for cell in row] for row in rows], "sourceKind": "upload",
            "spec": {"method": method, "columns": columns, **spec}}


def from_csv(method, name, **spec):
    with (FIXTURES / name).open(newline="") as source:
        headers, *rows = csv.reader(source)
    return packet(method, headers, rows, **spec)


def references():
    grouped = [(name, value) for name, start in (("A", 1), ("B", 3), ("C", 5)) for value in range(start, start + 3)]
    yield packet("descriptive", ["value"], [(x,) for x in range(1, 6)], {"y": "value"}), {
        "g1-mean": 3, "g1-q1": 2, "g1-q3": 4, "g1-sd": math.sqrt(2.5),
    }
    yield packet("welch", ["group", "value"], grouped[:6], {"y": "value", "group": "group"}), {
        "t": -math.sqrt(6), "df": 4, "mean-difference": -2,
    }
    yield packet("paired-t", ["a", "b"], [(1, 2), (3, 4), (4, 6)], {"x": "a", "y": "b"}), {
        "t": 4, "mean-difference": 4 / 3,
    }
    yield packet("one-sample-t", ["value"], [(1,), (2,), (3,)], {"y": "value"}, options={"reference": 1}), {
        "t": math.sqrt(3), "mean-difference": 1,
    }
    yield packet("anova", ["group", "value"], grouped, {"y": "value", "group": "group"}), {"f": 12, "eta": .8}
    yield packet("ols", ["x", "y"], enumerate([1, 4, 4, 7, 9]), {"x": "x", "y": "y"}), {
        "slope": 1.9, "intercept": 1.2, "rmse": math.sqrt(1.9 / 5),
    }
    yield packet("dissolution", ["time", "release"], [(t, 10 * math.sqrt(t)) for t in (0, 1, 4, 9, 16)],
                 {"x": "time", "y": "release"}, units={"x": "h", "y": "%"}), {
        "higuchi-rate": 10, "peppas-rate": .5, "peppas-k": .1,
    }
    yield from_csv("calibration", "profiles.csv", columns={"x": "time", "y": "signal"},
                   units={"x": "mg/L", "y": "AU"}, options={"unknownSignal": 6}), {
        "slope": 2, "intercept": 1, "inverse": 2.5,
    }
    yield from_csv("stability", "profiles.csv", columns={"x": "time", "y": "stability"},
                   units={"x": "d", "y": "%"}, options={"lowerLimit": 96}), {"slope": -3, "outside": 1}
    yield from_csv("pharmacokinetics", "profiles.csv", columns={"x": "time", "y": "concentration"},
                   units={"x": "h", "y": "mg/L"}), {
        "cmax": 16, "auc-observed": 22.5, "half-life": 1, "auc-infinity": 22.5 + 1 / math.log(2),
    }
    roles = ("study", "cohort", "outcome", "context", "measure", "effect", "se", "source", "decision", "reason", "risk")
    yield from_csv("meta-analysis", "screened-studies.csv", columns={key: key for key in roles},
                   units={"y": "AU"}, options={"reviewed": True}), {"pooled": 2, "q": 2, "q-p": math.exp(-1), "i2": 0}


def timings(call, repeats):
    durations = []
    for _ in range(repeats):
        started = time.perf_counter()
        call()
        durations.append((time.perf_counter() - started) * 1000)
    durations.sort()
    return {"runs": repeats, "medianMs": round(statistics.median(durations), 2),
            "p95Ms": round(durations[math.ceil(.95 * repeats) - 1], 2)}


def main():
    checked = 0
    max_error = 0.0
    for source, expected in references():
        result = analyze(source)
        found = {metric["id"]: metric["value"] for metric in result["metrics"]}
        for key, value in expected.items():
            if not math.isclose(value, found[key], rel_tol=1e-10, abs_tol=1e-12):
                raise ValueError(f"{source['spec']['method']} {key}: expected {value}, received {found[key]}")
            max_error = max(max_error, abs(found[key] - value))
            checked += 1

    rows = [(x, 2 * x + x % 7, str(x % 4)) for x in range(5000)]
    descriptive = packet("descriptive", ["predictor", "value", "group"], rows, {"y": "value", "group": "group"})
    regression = packet("ols", ["predictor", "value", "group"], rows, {"x": "predictor", "y": "value"})
    payload = json.dumps(regression).encode()
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}

    def isolated_execution():
        completed = subprocess.run([sys.executable, "-m", "scrapetx_science.worker", "statistics"],
                                   input=payload, capture_output=True, check=True, timeout=30, env=env)
        response = json.loads(completed.stdout)
        if response.get("result", {}).get("label") != "Ordinary least squares regression":
            raise ValueError(response.get("error", "The isolated statistics worker returned an unexpected result."))

    print(json.dumps({"referenceChecks": checked, "maxAbsoluteError": max_error, "rowsPerRun": len(rows),
                      "descriptiveWarm": timings(lambda: analyze(descriptive), 25),
                      "olsWarm": timings(lambda: analyze(regression), 25), "olsFreshProcess": timings(isolated_execution, 10),
                      "externalCalls": 0}, indent=2))


if __name__ == "__main__":
    main()
