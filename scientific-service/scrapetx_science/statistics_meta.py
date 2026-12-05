import math
from urllib.parse import urlsplit

import numpy as np
from scipy import stats

from .statistics_core import finite, metric, result
from .statistics_inputs import MISSING, numbers, require

FIELDS = ("study", "cohort", "outcome", "context", "measure", "effect", "se", "source", "decision", "reason", "risk")
SCALES = {"MD", "SMD", "logRR", "logOR", "logHR"}
RISKS = {"low", "some concerns", "high", "unclear"}


def source_link(value):
    try:
        link = urlsplit(value)
        return (len(value) <= 1200 and link.scheme == "https" and bool(link.hostname)
                and not (link.username or link.password or "\\" in value)
                and all(char.isprintable() and not char.isspace() for char in value))
    except ValueError:
        return False


def meta_analysis(data):
    options = data.options("reviewed", "model")
    model = options.get("model", "fixed")
    require(model in ("fixed", "random") and options.get("reviewed") is True,
            "Confirm reviewer-approved eligibility and comparability before pooling studies.")
    require(not data.spec["filters"], "Record exclusions in the screening decisions to preserve the review history.")
    require(data.spec["missing"] == "error", "Use explicit screening decisions for incomplete studies.")
    mapping = data.columns(FIELDS)
    frame = data.frame[list(mapping.values())].rename(columns={column: field for field, column in mapping.items()})
    frame = frame.apply(lambda column: column.str.strip())
    require(len(frame) <= 120, "Use up to 120 screened study rows per analysis.")
    decisions = frame["decision"].str.casefold()
    require(decisions.isin({"include", "exclude", "review"}).all() and not frame["reason"].str.casefold().isin(MISSING).any(),
            "Every study needs an explicit include, exclude or review decision and reason.")
    require(not frame["study"].str.casefold().isin(MISSING).any() and frame["study"].str.casefold().is_unique
            and frame["source"].map(source_link).all(),
            "Every screened row needs a unique study identifier and an HTTPS source link.")
    selected = frame.loc[decisions.eq("include")]
    count = len(selected)
    require(count >= (3 if model == "random" else 2), "Include at least two studies for fixed effects or three for random effects.")
    require(selected["cohort"].str.casefold().is_unique and not selected["cohort"].str.casefold().isin(MISSING).any(),
            "Use one estimate per independent cohort.")
    require(selected["source"].str.partition("#")[0].is_unique, "Use one included estimate per study source.")
    for column in ("outcome", "context", "measure"):
        require(selected[column].nunique() == 1 and not selected[column].str.casefold().isin(MISSING).any(),
                "Pool only a common outcome, comparison context and effect measure.")
    require(selected["risk"].str.casefold().isin(RISKS).all(), "Record a risk-of-bias judgment for every included study.")
    measure = selected["measure"].iloc[0]
    require(measure in SCALES, "Use MD, SMD, logRR, logOR or logHR consistently.")
    additive = measure in {"MD", "SMD"}
    unit = data.unit("y", selected) if measure == "MD" else ""
    require(measure != "MD" or bool(unit), "Provide the common unit for a mean difference.")
    effects, se = (numbers(selected[column], column) for column in ("effect", "se"))
    require((se >= 1e-12).all(), "Every included estimate needs a positive, usable standard error.")
    w = 1 / se ** 2
    fixed = np.dot(w, effects) / np.sum(w)
    q = np.dot(w, (effects - fixed) ** 2)
    df = count - 1
    c = np.sum(w) - np.dot(w, w) / np.sum(w)
    require(c > 0, "The study weights are too imbalanced for a stable pooled estimate.")
    tau = max(0.0, (q - df) / c)
    i2 = max(0.0, (q - df) / q) * 100 if q > 0 else 0.0
    pooled, half = fixed, stats.norm.ppf(.975) / math.sqrt(np.sum(w))
    if model == "random":
        adjusted = 1 / (se ** 2 + tau)
        pooled = np.dot(adjusted, effects) / np.sum(adjusted)
        scale = max(1.0, np.dot(adjusted, (effects - pooled) ** 2) / df)
        half = stats.t.ppf(.975, df) * math.sqrt(scale / np.sum(adjusted))

    def display(value):
        require(additive or abs(value) < 650, "The log effect or interval is outside the supported ratio scale.")
        return finite(value if additive else math.exp(value))

    studies = [{"row": int(row), "study": frame.loc[row, "study"][:160], "decision": decision,
                "reason": frame.loc[row, "reason"][:500], "risk": frame.loc[row, "risk"],
                "source": frame.loc[row, "source"]} for row, decision in decisions.items()]
    z = stats.norm.ppf(.975)
    plotted = [{"x": display(theta), "y": i, "lower": display(theta - z * error), "upper": display(theta + z * error),
                "row": int(row), "label": selected.loc[row, "study"][:120]}
               for i, (theta, error, row) in enumerate(zip(effects, se, selected.index))]
    shown = measure if additive else measure[3:]
    plotted.append({"x": display(pooled), "y": count, "lower": display(pooled - half), "upper": display(pooled + half),
                    "label": "Pooled " + shown})
    chart = {"type": "forest", "xLabel": shown, "yLabel": "Included study", "points": plotted,
             "reference": 0 if additive else 1, "logX": not additive, "totalPoints": len(plotted), "lines": []}
    audit = {"inputRows": data.initial_rows, "filteredRows": data.initial_rows - len(frame),
             "usedRows": [int(row) for row in selected.index], "missingRows": [], "missingPolicy": "error"}
    return result("Reviewed meta-analysis", [
        metric("pooled", "Pooled " + shown, display(pooled), unit, interval=(display(pooled - half), display(pooled + half))),
        metric("studies", "Included independent cohorts", count),
        metric("q", "Cochran Q", q), metric("q-p", "Heterogeneity p-value", stats.chi2.sf(q, df)),
        metric("i2", "I²", i2, "%"), metric("tau2", "DerSimonian–Laird τ²", tau, f"{unit}²" if unit else ""),
    ], audit, chart, details={"model": model, "effectMeasure": measure, "outcome": selected["outcome"].iloc[0],
                             "comparisonContext": selected["context"].iloc[0], "screening": studies},
        warnings=["Pooling uses the saved reviewer decisions and effect estimates. It cannot establish review completeness or verify clinical comparability.",
                  "Random-effects intervals use modified Hartung–Knapp adjustment. Heterogeneity estimates are uncertain with few studies."])
