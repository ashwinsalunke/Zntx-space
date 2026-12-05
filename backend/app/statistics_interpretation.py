import json
import re

from .ai import provider_payload, provider_request, provider_text
from .core import APIError, utc_now

SYSTEM = (
    "Select up to four interpretation entries that are most relevant to the supplied deterministic statistical result. "
    "Use only the offered IDs. Choose an order that highlights the main result and an appropriate uncertainty when available. "
    "Do not perform calculations or return additional facts, commentary, recommendations, or numbers."
)
DESCRIPTIONS = {
    "p": "A p-value describes how unusual the observed statistic would be under the stated null model and its assumptions.",
    "r-squared": "R² describes how much observed response variation the fitted linear model accounts for in this dataset.",
    "rmse": "Residual RMSE summarizes the size of fitted errors in the response unit.",
    "f": "The ANOVA statistic compares between-group and within-group variability.",
    "eta": "Eta squared describes the share of observed variability associated with the grouping in this analysis.",
    "cmax": "This is the largest observed concentration in the supplied single profile.",
    "tmax": "This is the first sampled time at which the largest observed concentration was recorded.",
    "auc-observed": "Observed AUC summarizes exposure over the supplied sampling interval.",
    "half-life": "The apparent half-life depends on the selected terminal samples and the log-linear fit.",
    "terminal-r2": "This describes how closely the logged terminal concentrations follow a line over the selected samples.",
    "auc-infinity": "This exposure estimate combines observed area with a terminal extrapolation.",
    "extrapolated": "The extrapolated share shows how much of the area estimate depends on the terminal model.",
    "last-observation": "This is the last recorded measurement in the selected stability series.",
    "outside": "The count summarizes the observed readings outside the entered specification limits.",
    "inverse": "This concentration estimate comes from inverting the fitted curve within the range covered by the standards.",
    "i2": "I² describes estimated inconsistency across the included studies and is uncertain with few studies.",
    "tau2": "Tau squared estimates between-study variance on the analysis scale.",
    "studies": "The cohort count reflects the saved screening and independent-cohort decisions.",
    "max-release": "This is the maximum cumulative release observed in the selected profile.",
}


def candidates(result):
    allowed = {}
    method = result["spec"]["method"]

    def add(item, theme, explanation):
        identity = f"choice-{len(allowed) + 1}"
        allowed[identity] = {"metricId": item["id"], "estimate": item["value"], "theme": theme,
                             "explanation": explanation}
        if item.get("interval"):
            allowed[identity]["interval"] = item["interval"]

    for item in result["metrics"]:
        identity = item["id"]
        if explanation := DESCRIPTIONS.get(identity):
            add(item, identity, explanation)
        if identity in {"slope", "mean-difference", "pooled"} and item.get("interval"):
            interval = item["interval"]
            reference = result.get("chart", {}).get("reference", 0) if identity == "pooled" else 0
            if interval["lower"] <= reference <= interval["upper"]:
                add(item, "interval-includes-reference", "The interval includes the null reference under this model.")
            else:
                add(item, "interval-excludes-reference", "The reported interval lies on one side of the null reference under this model.")
        if method == "dissolution" and identity.endswith("-r2"):
            add(item, "kinetic-fit", "This compares model fit on the observed response scale. Check which time points entered the fit.")
        if re.fullmatch(r"g[0-9]+-(?:mean|median|sd)", identity) and len(allowed) < 18:
            heading = {"mean": "Center (mean)", "median": "Center (median)", "sd": "Variation"}[identity.split("-")[-1]]
            add(item, heading, "This statistic describes the measured observations selected for the calculation.")
    if not allowed:
        first = result["metrics"][0]
        add(first, "observed-result", "Review this estimate alongside the original observations and the method’s assumptions.")
    return allowed


async def interpret_result(ai, computation):
    if ai.config.adapter != "google" or not ai.config.configured:
        raise APIError(503, "Configure the Gemini connection to request ScrapeTx AI interpretation.")
    allowed = candidates(computation)
    schema = {"type": "object", "additionalProperties": False, "required": ["selected"], "properties": {"selected": {
        "type": "array", "minItems": 1, "maxItems": min(4, len(allowed)), "items": {"type": "string", "enum": list(allowed)},
    }}}
    packet = json.dumps({"method": computation["spec"]["method"], "choices": allowed}, allow_nan=False)
    payload = provider_request(ai.config, SYSTEM, packet, schema, max_tokens=1024)
    text = provider_text(ai.config, provider_payload(await ai.call("capacity", payload)))
    try:
        answer = json.loads(text)
        ids = answer.get("selected") if isinstance(answer, dict) and set(answer) == {"selected"} else None
        if (not isinstance(ids, list) or not 1 <= len(ids) <= min(4, len(allowed))
                or any(not isinstance(key, str) or key not in allowed for key in ids) or len(set(ids)) != len(ids)):
            raise ValueError("Unexpected interpretation identifier")
    except (ValueError, RecursionError) as exc:
        raise APIError(502, "ScrapeTx AI returned an unsupported interpretation. The computed analysis is still available.") from exc
    return {"provider": "ScrapeTx AI", "createdAt": utc_now(),
            "statements": [{name: allowed[key][name] for name in ("metricId", "explanation")} for key in ids]}
