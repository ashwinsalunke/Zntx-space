import math

import numpy as np
from scipy import stats

from .limits import ScienceError
from .statistics_core import compound_unit, finite, fit_line, linear_metrics, linear_plot, metric, observed_chart, result
from .statistics_inputs import option_number, require

TIME_UNITS = {"s", "min", "h", "d"}


def ordered_profile(data, *, concentration=False):
    frame, audit = data.prepare(("x", "y"))
    data.confirm_scope(frame)
    frame = frame.sort_values("x", kind="stable")
    x, y = frame["x"].to_numpy(), frame["y"].to_numpy()
    xunit, yunit = data.unit("x", frame), data.unit("y", frame)
    require(xunit in TIME_UNITS, "Choose a time unit of s, min, h or d.")
    require(len(x) >= 3 and (x >= 0).all() and (np.diff(x) > 0).all(),
            "Use at least three distinct, nonnegative times for one profile.")
    if concentration:
        require(bool(yunit) and (y >= 0).all(), "Provide a concentration unit and nonnegative concentrations.")
    return frame, audit, x, y, xunit, yunit


def dissolution(data):
    data.options()
    frame, audit, x, y, xunit, yunit = ordered_profile(data)
    require(yunit == "%" and ((y >= 0) & (y <= 100)).all(), "Release must be entered as cumulative percent between 0 and 100.")
    require((np.diff(y) >= -1e-9).all(), "Cumulative release decreases. Review the source or isolate one consistent profile.")
    metrics = [metric("max-release", "Maximum observed release", np.max(y), "%")]
    lines, selected, warnings = [], {}, []
    all_rows = np.ones(len(x), dtype=bool)
    candidates = [
        ("zero-order", "Zero-order", all_rows, lambda t: t, lambda p: p, lambda p: p, "%/" + xunit),
        ("first-order", "First-order", y < 100, lambda t: t, lambda p: np.log1p(-p / 100),
         lambda p: -100 * np.expm1(p), "1/" + xunit),
        ("higuchi", "Higuchi", all_rows, np.sqrt, lambda p: p, lambda p: p, "%/√" + xunit),
        ("peppas", "Korsmeyer–Peppas", (x > 0) & (y > 0) & (y <= 60),
         np.log, lambda p: np.log(p / 100), lambda p: 100 * np.exp(p), ""),
    ]
    for key, label, keep, transform_time, transform_release, invert, unit in candidates:
        at, observed = x[keep], y[keep]
        if len(at) < 3 or np.var(observed) == 0:
            warnings.append(f"{label} needs at least three eligible points with varying release.")
            continue
        try:
            fit, center, scale = fit_line(transform_time(at), transform_release(observed))
            rate = fit.params[1] / scale
            intercept = fit.params[0] - rate * center
            estimated = invert(fit.fittedvalues)
            curve = np.linspace(at[0], at[-1], 32)
            modeled = invert(intercept + rate * transform_time(curve))
            if not np.isfinite(modeled).all() or not np.isfinite(estimated).all():
                raise ScienceError("Fit outside the supported numerical range.")
            residual = np.sum((observed - estimated) ** 2)
            total = np.sum((observed - observed.mean()) ** 2)
            indexes = frame.index[keep]
            model_metrics = [
                metric(key + "-rate", label + (" exponent n" if key == "peppas" else " rate"),
                       -rate if key == "first-order" else rate, unit, rows=indexes),
                metric(key + "-rmse", label + " observed-scale RMSE", np.sqrt(residual / len(at)), "%", rows=indexes),
                metric(key + "-r2", label + " observed-scale R²", 1 - residual / total, rows=indexes),
            ]
            if key == "peppas":
                model_metrics.append(metric("peppas-k", "Korsmeyer–Peppas coefficient k", math.exp(intercept), f"{xunit}^−n", rows=indexes))
            metrics.extend(model_metrics)
            lines.append({"label": label, "points": [{"x": finite(v), "y": finite(p)} for v, p in zip(curve, modeled)]})
            selected[label] = len(at)
        except (ScienceError, OverflowError):
            warnings.append(f"{label} could not be fitted within the supported numerical range.")
    return result("Dissolution and release kinetics", metrics, audit,
                  observed_chart(x, y, frame.index, "Time (" + xunit + ")", "Release (%)", connect=True, lines=lines),
                  details={"pointsPerModel": selected}, warnings=[
                      "Fits describe a single observed profile. Compare fit metrics within the same points and response scale.",
                      "First-order fitting omits endpoints at 100% release. Korsmeyer–Peppas uses positive times and release above 0% through 60%.",
                      *warnings,
                  ])


def calibration(data):
    options = data.options("unknownSignal")
    unknown = option_number(options, "unknownSignal")
    frame, audit = data.prepare(("x", "y"))
    data.confirm_scope(frame)
    x, y = frame["x"].to_numpy(), frame["y"].to_numpy()
    xunit, yunit = data.unit("x", frame), data.unit("y", frame)
    require(len(np.unique(x)) >= 3 and (x >= 0).all() and xunit and yunit,
            "Use at least three distinct nonnegative reference concentrations with concentration and signal units.")
    fit, center, scale = fit_line(x, y)
    beta = fit.params[1] / scale
    require(beta != 0 and math.isfinite(beta), "This response has no usable calibration slope.")
    metrics = linear_metrics(fit, center, scale, xunit, yunit)
    details = {"standardsMin": finite(min(x)), "standardsMax": finite(max(x))}
    warnings = ["Unweighted linear fit. Review residuals and calibration acceptance criteria for the assay."]
    if unknown is not None:
        details["unknownSignal"] = unknown
        predicted = center + (unknown - fit.params[0]) / beta
        if min(x) <= predicted <= max(x):
            metrics.append(metric("inverse", "Concentration estimated from supplied signal", predicted, xunit))
        else:
            warnings.append("The supplied signal falls outside the fitted calibration range. The concentration was withheld.")
    return result("Linear calibration curve", metrics, audit,
                  observed_chart(x, y, frame.index, "Concentration (" + xunit + ")", "Signal (" + yunit + ")",
                                 lines=[linear_plot(fit, center, scale, x, band=True)]),
                  details=details, warnings=warnings)


def stability(data):
    options = data.options("lowerLimit", "upperLimit")
    lower, upper = (option_number(options, name) for name in ("lowerLimit", "upperLimit"))
    require(lower is None or upper is None or lower < upper, "The lower specification must be below the upper specification.")
    frame, audit, x, y, xunit, yunit = ordered_profile(data)
    require(bool(yunit), "Provide the unit of the stability measurement.")
    outside = ((y < lower) if lower is not None else np.zeros(len(y), dtype=bool)) | (
        (y > upper) if upper is not None else np.zeros(len(y), dtype=bool))
    metrics = [metric("last-observation", "Last observed value", y[-1], yunit, rows=[frame.index[-1]])]
    warnings = ["This assesses one observed series. Use an approved protocol for a shelf-life or batch-pooling decision."]
    lines = []
    if np.var(y) > 0:
        fit, center, scale = fit_line(x, y)
        metrics.extend(linear_metrics(fit, center, scale, xunit, yunit))
        lines.append(linear_plot(fit, center, scale, x, band=True))
    else:
        metrics.append(metric("slope", "Observed slope", 0, compound_unit(yunit, xunit)))
        warnings.append("The recorded response is constant. Fit intervals and goodness of fit were withheld.")
    for name, limit in (("Lower specification", lower), ("Upper specification", upper)):
        if limit is not None:
            lines.append({"label": name, "points": [{"x": finite(t), "y": limit} for t in (x[0], x[-1])]})
    if lower is not None or upper is not None:
        metrics.append(metric("outside", "Observations outside specifications", np.count_nonzero(outside), rows=frame.index))
    return result("Observed stability analysis", metrics, audit,
                  observed_chart(x, y, frame.index, "Time (" + xunit + ")", yunit, connect=True, lines=lines),
                  details={"lowerLimit": lower, "upperLimit": upper, "outsideRows": [int(row) for row in frame.index[outside]]},
                  warnings=warnings)


def pharmacokinetics(data):
    options = data.options("terminalPoints")
    count = options.get("terminalPoints", 3)
    require(type(count) is int and 3 <= count <= 8, "Use three to eight points for the terminal slope.")
    frame, audit, x, y, xunit, yunit = ordered_profile(data, concentration=True)
    require(np.max(y) > 0, "There are no positive concentration measurements.")
    peak = int(np.argmax(y))
    curve = np.trapezoid(y, x)
    area_unit = yunit + " × " + xunit
    metrics = [
        metric("cmax", "Maximum observed concentration", y[peak], yunit, rows=[frame.index[peak]]),
        metric("tmax", "Time of first observed maximum", x[peak], xunit, rows=[frame.index[peak]]),
        metric("auc-observed", "AUC over observed times", curve, area_unit),
    ]
    warnings = ["Single-profile noncompartmental summary. Observed AUC uses the linear trapezoid without a pre-sample assumption."]
    if len(x) - count > peak and (y[-count:] > 0).all():
        terminal = stats.linregress(x[-count:], np.log(y[-count:]))
        if terminal.slope < 0:
            rate = -terminal.slope
            remaining = y[-1] / rate
            if np.isfinite(remaining) and np.isfinite(math.log(2) / rate):
                rows = frame.index[-count:]
                metrics.extend([
                    metric("lambda-z", "Terminal elimination rate", rate, "1/" + xunit, rows=rows),
                    metric("half-life", "Apparent terminal half-life", math.log(2) / rate, xunit, rows=rows),
                    metric("terminal-r2", "Terminal log-linear R²", terminal.rvalue ** 2, rows=rows),
                    metric("auc-infinity", "AUC with terminal extrapolation", curve + remaining, area_unit),
                    metric("extrapolated", "Extrapolated share of AUC", 100 * remaining / (curve + remaining), "%"),
                ])
                if remaining / (curve + remaining) > .2 or terminal.rvalue ** 2 < .8:
                    warnings.append("The terminal projection is sensitive to fit quality or the share of extrapolated area.")
    if not any(item["id"] == "lambda-z" for item in metrics):
        warnings.append("Terminal half-life and extrapolated AUC require a decreasing fit to positive post-peak observations.")
    return result("Noncompartmental pharmacokinetics", metrics, audit,
                  observed_chart(x, y, frame.index, "Time (" + xunit + ")", "Concentration (" + yunit + ")", connect=True),
                  details={"observedFrom": finite(x[0]), "observedTo": finite(x[-1]), "terminalPointsRequested": count}, warnings=warnings)
