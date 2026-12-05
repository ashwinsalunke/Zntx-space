from importlib.metadata import version

from .limits import STATISTICS_VERSION
from .statistics_core import anova, describe, regression, t_test
from .statistics_inputs import Dataset, require
from .statistics_meta import meta_analysis
from .statistics_pharma import calibration, dissolution, pharmacokinetics, stability

METHODS = {
    "descriptive": describe, "welch": t_test, "paired-t": t_test, "one-sample-t": t_test,
    "anova": anova, "ols": regression, "dissolution": dissolution, "calibration": calibration,
    "stability": stability, "pharmacokinetics": pharmacokinetics, "meta-analysis": meta_analysis,
}


def analyze(packet):
    dataset = Dataset.load(packet)
    method = METHODS.get(dataset.spec["method"])
    require(method is not None, "That statistical method is unavailable.")
    return {"engineVersion": STATISTICS_VERSION,
            "libraries": {library: version(library) for library in ("numpy", "scipy", "pandas", "statsmodels")},
            "spec": dataset.spec, **method(dataset)}
