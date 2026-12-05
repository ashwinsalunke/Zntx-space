import unittest

from benchmark_statistics import FIXTURES, analyze, packet
from scrapetx_science.limits import ScienceError


class BetaAccuracy(unittest.TestCase):
    def test_nist_norris(self):
        data = (FIXTURES / "Norris.dat").read_text().rsplit("Data:", 1)[1]
        rows = [line.split() for line in data.splitlines()[1:] if line.strip()]
        self.assertEqual(len(rows), 36)
        result = analyze(packet("ols", ["y", "x"], rows, {"x": "x", "y": "y"}))
        metrics = {m["id"]: m["value"] for m in result["metrics"]}
        self.assertAlmostEqual(metrics["intercept"], -0.262323073774029, delta=1e-10)
        self.assertAlmostEqual(metrics["slope"], 1.00211681802045, delta=1e-12)

    def test_underflow_is_not_zero(self):
        def run(value):
            return analyze(packet("descriptive", ["y"], [[value], [1], [2]], {"y": "y"}))
        for value in ("1e-400", "-1e-200"):
            with self.assertRaisesRegex(ScienceError, "Rescale"):
                run(value)
        run("0e-400")
