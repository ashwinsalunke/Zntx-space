import math

import numpy as np
from scipy import stats
from statsmodels.regression.linear_model import OLS

from .statistics_inputs import option_number, require

CONFIDENCE = .95
MAX_POINTS = 360


def finite(value):
    value = float(value)
    require(math.isfinite(value), "The input does not support a finite statistic.")
    return value


def metric(identity, label, value, unit="", *, interval=None, rows=None):
    item = {"id": identity, "label": label, "value": finite(value), "unit": unit}
    if interval is not None:
        item["interval"] = {"lower": finite(interval[0]), "upper": finite(interval[1]), "level": CONFIDENCE}
    if rows is not None:
        item["rows"] = [int(row) for row in rows]
    return item


def result(label, metrics, audit, chart, *, warnings=(), details=None):
    return {"label": label, "metrics": metrics, "preprocessing": audit, "chart": chart, "warnings": list(warnings),
            "details": details or {}}


def points(x, y, indexes, *, labels=None, series="Observed"):
    take = np.linspace(0, len(x) - 1, min(len(x), MAX_POINTS), dtype=int)
    return [{"x": finite(x[i]), "y": finite(y[i]), "row": int(indexes[i]), "series": series,
             "label": (str(labels[i])[:120] if labels is not None else f"Observation {int(indexes[i]) + 1}")}
            for i in take]


def observed_chart(x, y, indexes, xlabel, ylabel, *, connect=False, lines=()):
    return {"type": "scatter", "xLabel": xlabel, "yLabel": ylabel, "points": points(x, y, indexes),
            "lines": list(lines), "connect": connect, "totalPoints": len(x)}


def groups(frame, *, maximum=16):
    grouped = list(frame.groupby("group", sort=True, dropna=False)) if "group" in frame else [("All observations", frame)]
    require(len(grouped) <= maximum, f"Filter or combine the input to use at most {maximum} groups.")
    return grouped


def grouped_chart(grouped, unit):
    remaining = MAX_POINTS
    plotted, labels = [], []
    total = sum(len(frame) for _, frame in grouped)
    for index, (name, frame) in enumerate(grouped):
        labels.append(str(name)[:120])
        portion = min(len(frame), max(1, (remaining * len(frame)) // (total - sum(len(item) for _, item in grouped[:index]))))
        keys = np.linspace(0, len(frame) - 1, portion, dtype=int)
        for offset in keys:
            plotted.append({"x": index, "y": finite(frame["y"].iloc[offset]), "row": int(frame.index[offset]),
                            "label": str(name)[:120], "series": str(name)[:120]})
        remaining -= portion
    return {"type": "scatter", "xLabel": "Group", "yLabel": unit or "Value", "points": plotted, "categories": labels,
            "lines": [], "connect": False, "totalPoints": total}


def describe(data):
    data.options()
    frame, audit = data.prepare(("y",), ("group",) if "group" in data.spec["columns"] else ())
    data.confirm_scope(frame)
    unit = data.unit("y", frame)
    grouped = groups(frame)
    metrics = []
    for index, (name, group) in enumerate(grouped):
        values = group["y"].to_numpy()
        n = len(values)
        mean = np.mean(values)
        sd = np.std(values, ddof=1) if n > 1 else None
        quartiles = np.quantile(values, [.25, .5, .75], method="linear")
        ci = None
        if sd is not None:
            half = stats.t.ppf(.975, n - 1) * sd / math.sqrt(n)
            ci = (mean - half, mean + half)
        stats_rows = [("n", "Sample size", n, ""), ("mean", "Mean", mean, unit), ("median", "Median", quartiles[1], unit),
                      ("q1", "First quartile", quartiles[0], unit), ("q3", "Third quartile", quartiles[2], unit),
                      ("min", "Minimum", np.min(values), unit), ("max", "Maximum", np.max(values), unit)]
        if sd is not None:
            stats_rows.append(("sd", "Sample standard deviation", sd, unit))
        metrics.extend(metric(f"g{index + 1}-{key}", f"{name} · {label}", value, measure,
                              interval=ci if key == "mean" else None, rows=group.index if len(grouped) > 1 else None)
                       for key, label, value, measure in stats_rows)
    return result("Descriptive statistics", metrics, audit, grouped_chart(grouped, unit),
                  warnings=["Mean intervals use Student’s t distribution and assume independent observations."])


def t_test(data):
    method = data.spec["method"]
    group_labels = ()
    if method == "welch":
        data.options()
        frame, audit = data.prepare(("y",), ("group",))
        grouped = groups(frame, maximum=2)
        require(len(grouped) == 2 and min(len(group) for _, group in grouped) >= 2,
                "Welch’s test needs exactly two groups with at least two observations each.")
        group_labels = [str(name)[:120] for name, _ in grouped]
        a, b = (group["y"].to_numpy() for _, group in grouped)
        require(np.var(a) + np.var(b) > 0, "Welch’s test needs nonzero combined sample variation.")
        tested = stats.ttest_ind(a, b, equal_var=False)
        effect = a.mean() - b.mean()
        label = "Welch two-sample t-test"
        chart = grouped_chart(grouped, data.unit("y", frame))
    elif method == "paired-t":
        data.options()
        frame, audit = data.prepare(("x", "y"))
        a, b = frame["y"].to_numpy(), frame["x"].to_numpy()
        require(len(a) >= 2 and np.var(a - b) > 0, "A paired test needs at least two varying within-row differences.")
        require(not data.unit("x", frame) or not data.unit("y", frame) or data.unit("x", frame) == data.unit("y", frame),
                "Paired values must use the same unit.")
        tested = stats.ttest_rel(a, b)
        effect = np.mean(a - b)
        label = "Paired t-test"
        chart = observed_chart(b, a, frame.index, "First measurement", "Second measurement")
    else:
        opts = data.options("reference")
        reference = option_number(opts, "reference")
        require(reference is not None, "Enter the reference mean for this test.")
        frame, audit = data.prepare(("y",))
        a = frame["y"].to_numpy()
        require(len(a) >= 2 and np.var(a) > 0, "The test needs at least two observations with nonzero variation.")
        tested = stats.ttest_1samp(a, reference)
        effect = a.mean() - reference
        label = "One-sample t-test"
        chart = grouped_chart(groups(frame), data.unit("y", frame))
    data.confirm_scope(frame)
    ci = tested.confidence_interval(CONFIDENCE)
    offset = reference if method == "one-sample-t" else 0
    metrics = [metric("mean-difference", "Mean difference", effect, data.unit("y", frame), interval=(ci.low - offset, ci.high - offset)),
               metric("t", "t statistic", tested.statistic), metric("df", "Degrees of freedom", tested.df),
               metric("p", "Two-sided p-value", tested.pvalue)]
    details = {"contrast": " − ".join(group_labels)} if group_labels else {}
    if method == "paired-t":
        details["contrast"] = "Second measurement − first measurement"
    if method == "one-sample-t":
        details["reference"] = reference
    return result(label, metrics, audit, chart, details=details,
                  warnings=["Check independence and the distribution of observations or within-row differences before interpreting inference."])


def anova(data):
    data.options()
    frame, audit = data.prepare(("y",), ("group",))
    data.confirm_scope(frame)
    grouped = groups(frame)
    require(len(grouped) >= 2 and all(len(group) >= 2 for _, group in grouped), "Use at least two groups with two observations each.")
    values = [group["y"].to_numpy() for _, group in grouped]
    overall = frame["y"].mean()
    between = sum(len(sample) * (sample.mean() - overall) ** 2 for sample in values)
    within = sum(np.sum((sample - sample.mean()) ** 2) for sample in values)
    require(within > 0, "One-way ANOVA needs nonzero within-group variation.")
    tested = stats.f_oneway(*values)
    return result("One-way ANOVA", [
        metric("f", "F statistic", tested.statistic), metric("p", "p-value", tested.pvalue),
        metric("df-between", "Between-group degrees of freedom", len(grouped) - 1),
        metric("df-within", "Within-group degrees of freedom", len(frame) - len(grouped)),
        metric("eta", "Eta squared", between / (between + within)),
    ], audit, grouped_chart(grouped, data.unit("y", frame)), warnings=[
        "Classical ANOVA assumes independent observations, approximately normal residuals, and comparable group variances.",
        "The omnibus result does not identify which groups differ.",
    ])


def fit_line(x, y):
    require(len(x) >= 3 and len(np.unique(x)) >= 2 and np.var(y) > 0,
            "Linear fitting needs at least three observations, two distinct predictors, and a varying response.")
    center, scale = float(np.mean(x)), float(np.std(x))
    require(math.isfinite(scale) and scale > 0, "The predictor variation is too small for a stable fit.")
    design = np.column_stack((np.ones(len(x)), (x - center) / scale))
    fit = OLS(y, design, missing="raise").fit()
    require(fit.model.rank == 2, "The linear fit could not separate slope and intercept.")
    return fit, center, scale


def linear_metrics(fit, center, scale, xunit, yunit):
    slope = fit.t_test([0, 1 / scale])
    constant = fit.t_test([1, -center / scale])
    return [
        metric("slope", "Slope", slope.effect[0], compound_unit(yunit, xunit), interval=slope.conf_int()[0]),
        metric("intercept", "Intercept", constant.effect[0], yunit, interval=constant.conf_int()[0]),
        metric("r-squared", "R²", fit.rsquared),
        metric("rmse", "Residual RMSE", np.sqrt(np.mean(fit.resid ** 2)), yunit),
        metric("n", "Observations", fit.nobs),
    ]


def compound_unit(numerator, denominator):
    return f"{numerator or '1'}/{denominator}" if denominator else numerator


def linear_plot(fit, center, scale, x, *, label="OLS fit", band=False):
    axis = np.linspace(float(min(x)), float(max(x)), 41 if band else 2)
    prediction = fit.get_prediction(np.column_stack((np.ones(len(axis)), (axis - center) / scale))).summary_frame()
    samples = [{"x": finite(at), "y": finite(y)} for at, y in zip(axis, prediction["mean"])]
    if band:
        for sample, lo, hi in zip(samples, prediction["mean_ci_lower"], prediction["mean_ci_upper"]):
            sample.update(lower=finite(lo), upper=finite(hi))
    return {"label": label, "points": samples}


def regression(data):
    data.options()
    frame, audit = data.prepare(("x", "y"))
    data.confirm_scope(frame)
    x, y = frame["x"].to_numpy(), frame["y"].to_numpy()
    xunit, yunit = data.unit("x", frame), data.unit("y", frame)
    fit, center, scale = fit_line(x, y)
    return result("Ordinary least squares regression", linear_metrics(fit, center, scale, xunit, yunit), audit,
                  observed_chart(x, y, frame.index, xunit or "Predictor", yunit or "Response",
                                 lines=[linear_plot(fit, center, scale, x, band=True)]),
                  warnings=["Intervals describe the fitted mean. Check linearity, independence and residual variance. Association alone cannot establish causation."])
