import re
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP, localcontext
from uuid import uuid4

from ..core import APIError
from ..knowledge_graph.model import https

RECORD_ID = re.compile(r"[a-f0-9]{32}\Z")
PROJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
LABELS = {
    "experiment": "Experiment", "protocol": "Protocol", "formulation": "Formulation",
    "sample": "Sample", "plan": "Research plan", "milestone": "Milestone", "report": "Research report",
}
FIELDS = {
    "experiment": {
        "objective": "Research objective", "hypothesis": "Hypothesis", "design": "Experimental design",
        "materials": "Materials", "methods": "Methods", "independentVariables": "Independent variables",
        "dependentVariables": "Dependent variables", "controls": "Controls and control groups",
        "groups": "Experimental groups", "replicates": "Replicates", "schedule": "Measurement schedule",
        "expectedData": "Expected units and data format", "inclusion": "Inclusion criteria",
        "exclusion": "Exclusion criteria", "confounders": "Potential confounders",
        "proposedStatistics": "Proposed statistical methods", "conditions": "Experimental conditions",
        "equipment": "Equipment references", "deviations": "Experiment-specific deviations",
        "interpretation": "Interpretation", "limitations": "Limitations", "conclusions": "Conclusions",
    },
    "protocol": {"purpose": "Purpose", "materials": "Materials", "equipment": "Equipment", "scope": "Scope and limits"},
    "formulation": {"identifier": "Formulation identifier", "dosageForm": "Dosage form",
                    "batchId": "Research batch identifier", "evaluation": "Experimental evaluation",
                    "limitations": "Limitations"},
    "sample": {"sampleId": "Sample identifier", "batchId": "Batch identifier", "chemicalLabel": "Chemical identifier as recorded",
               "supplier": "Supplier reference", "storage": "Recorded storage conditions", "expiry": "Expiry or retest information",
               "handling": "Sample history note"},
    "plan": {"objective": "Research objective", "gap": "Research gap", "plannedWork": "Planned work",
             "criteria": "Evaluation criteria", "limitations": "Limitations"},
    "milestone": {"objective": "Objective", "dueDate": "Target date", "criteria": "Completion criteria", "outcome": "Recorded outcome"},
    "report": {"abstract": "Abstract", "introduction": "Introduction", "objective": "Research objective",
               "background": "Literature background", "discussion": "Discussion", "limitations": "Limitations",
               "conclusion": "Conclusion", "appendices": "Appendices and reproducibility notes"},
}
EXPERIMENT_RESULTS = {"deviations", "interpretation", "limitations", "conclusions"}
UNITS = {"µg": Decimal(".000001"), "ug": Decimal(".000001"), "μg": Decimal(".000001"),
         "mcg": Decimal(".000001"), "mg": Decimal(".001"), "g": Decimal(1), "kg": Decimal(1000)}
NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,9})?\Z")
ROLES = ("Active ingredient", "Excipient", "Solvent", "Other")
LINK_KINDS = {"paper", "note", "document", "report", "file", "measurement", "figure", "digitized",
              "molecule", "dataset", "analysis", "graph", "snapshot", "entity", "reference"}
RELATED = {
    "experiment": {"sample", "formulation", "plan", "milestone"},
    "formulation": {"experiment", "sample"},
    "sample": {"experiment", "formulation"},
    "plan": {"milestone", "experiment"},
    "milestone": {"plan", "experiment"},
    "report": {"experiment", "protocol", "formulation", "sample", "plan", "milestone"},
    "protocol": set(),
}
ASSOCIATIONS = {"links", "related", "protocol"}
ALLOWED = {"fields", *ASSOCIATIONS, "steps", "composition"}
INACTIVE = {"under_review", "archived"}


def invalid(message):
    return APIError(422, message)


def object_fields(value, allowed):
    if not isinstance(value, dict) or value.keys() - set(allowed):
        raise invalid("This request contains unsupported fields.")
    return value


def short(value, label, maximum, *, required=False):
    if not isinstance(value, str) or len(value) > maximum or any(
        ord(char) < 32 and char not in "\t\n\r" or 0xD800 <= ord(char) <= 0xDFFF or ord(char) == 127 for char in value
    ):
        raise invalid(f"{label} must contain valid text up to {maximum} characters.")
    value = value.strip()
    if required and not value:
        raise invalid(f"Enter {label.lower()}.")
    return value


def identifier(value, field=RECORD_ID):
    if not isinstance(value, str) or not field.fullmatch(value):
        raise invalid("Choose a valid record identifier.")
    return value


def integer(value, label, maximum=80):
    if type(value) is not int or not 1 <= value <= maximum:
        raise invalid(f"{label} must be a whole number between 1 and {maximum}.")
    return value


def sequence(value, maximum, label):
    if not isinstance(value, list) or len(value) > maximum:
        raise invalid(f"{label} can include up to {maximum} entries.")
    return value


def format_decimal(number):
    value = format(number, "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def mass(value, label):
    supplied = object_fields(value, {"amount", "unit"})
    amount = short(supplied.get("amount", ""), f"{label} amount", 24)
    unit = short(supplied.get("unit", ""), f"{label} unit", 9)
    if unit and unit not in UNITS:
        raise invalid(f"{label} requires a mass unit: µg, mg, g or kg.")
    if amount and (not NUMBER.fullmatch(amount) or Decimal(amount) <= 0):
        raise invalid(f"{label} requires a positive decimal quantity within the supported range.")
    return {"amount": amount, "unit": unit}, Decimal(amount) * UNITS[unit] if amount and unit else None


def formulation(value, links):
    with localcontext(prec=50):
        return composition_with_fixed_precision(value, links)


def composition_with_fixed_precision(value, links):
    supplied = object_fields(value, {"batchSize", "ingredients"})
    batch, declared = mass(supplied.get("batchSize", {}), "Batch size")
    chemical_links = {link["key"] for link in links if link["kind"] in {"molecule", "reference"}
                      or link["kind"] == "entity" and link["details"].get("entityKind") in {"compound", "drug", "excipient"}}
    ingredients = []
    converted = []
    for index, item in enumerate(sequence(supplied.get("ingredients", []), 30, "The formulation"), 1):
        item = object_fields(item, {"name", "role", "amount", "unit", "sourceKey"})
        name = short(item.get("name", ""), f"ingredient {index} name", 160, required=True)
        role = short(item.get("role", ""), f"ingredient {index} role", 32)
        if role not in ROLES:
            raise invalid("Choose a role for each ingredient.")
        quantity, grams = mass({key: item.get(key, "") for key in ("amount", "unit")}, f"Ingredient {index}")
        source_key = item.get("sourceKey") or ""
        if source_key and (not isinstance(source_key, str) or source_key not in chemical_links):
            raise invalid("Choose a linked chemical identity or reference for this ingredient.")
        ingredients.append({"name": name, "role": role, **quantity, "sourceKey": source_key})
        converted.append(grams)
    total = sum((grams for grams in converted if grams is not None), Decimal(0))
    complete = bool(ingredients) and all(grams is not None for grams in converted)
    summary = {
        "basis": "mass", "method": "mass-fraction-v1", "complete": complete, "knownTotalGrams": format_decimal(total),
        "declaredGrams": format_decimal(declared) if declared is not None else None,
        "differenceGrams": format_decimal(total - declared) if declared is not None and complete else None,
        "matchesBatchSize": total == declared if declared is not None and complete else None,
        "ingredients": [
            {"grams": format_decimal(grams) if grams is not None else None,
             "weightPercent": format_decimal((100 * grams / total).quantize(Decimal(".000001"), rounding=ROUND_HALF_UP))
             if complete else None}
            for grams in converted
        ],
    }
    return {"batchSize": batch, "ingredients": ingredients}, summary


def editable_fields(kind, data, patch):
    allowed = FIELDS[kind]
    for field, value in object_fields(patch, allowed).items():
        if field == "replicates":
            data["fields"][field] = integer(value, "Replicates", 100000) if value is not None else None
        else:
            data["fields"][field] = short(value, allowed[field], 4000)


def empty_data():
    return {"fields": {}, "links": [], "related": []}


def prepare_changes(kind, previous, patch, resolved):
    data = deepcopy(previous)
    if "fields" in patch:
        editable_fields(kind, data, patch["fields"])
    data.update(resolved)
    if "steps" in patch:
        if kind != "protocol":
            raise invalid("Structured steps belong to protocols.")
        data["steps"] = [short(step, "Protocol step", 1400, required=True)
                         for step in sequence(patch["steps"], 32, "A protocol")]
    if "composition" in patch and kind != "formulation":
        raise invalid("Composition belongs to a formulation.")
    if kind == "formulation":
        data["composition"], data["calculation"] = formulation(patch.get("composition", data.get("composition", {})), data["links"])
    return data


def append_observation(data, payload, actor, at, *, correcting):
    payload = object_fields(payload, {"note", "value", "unit", "sourceKeys", "corrects", "reason"})
    values = data.setdefault("observations", [])
    if len(values) >= 80:
        raise invalid("This experiment has reached its observation limit. Link a source dataset for more readings.")
    note = short(payload.get("note", ""), "Observation", 1400, required=True)
    unit = short(payload.get("unit", ""), "Original unit", 48)
    value = short(payload.get("value", ""), "Observed value", 64)
    if bool(value) != bool(unit):
        raise invalid("Supply both the original value and its unit. Use 1 for a dimensionless reading.")
    if value and not re.fullmatch(r"[+-]?[0-9]{1,22}(?:\.[0-9]{1,16})?(?:[eE][+-]?[0-9]{1,3})?", value):
        raise invalid("Enter the observed numerical value as recorded.")
    source_keys = sequence(payload.get("sourceKeys", []), 8, "An observation")
    eligible = {item["key"] for item in data["links"]}
    if any(not isinstance(key, str) or key not in eligible for key in source_keys):
        raise invalid("Choose observation sources from this record's verified links.")
    row = {"id": uuid4().hex, "note": note, "value": value, "unit": unit, "sourceKeys": list(dict.fromkeys(source_keys)),
           "recordedAt": at, "actor": actor, "dataKind": "observed"}
    if correcting:
        target = identifier(payload.get("corrects"))
        if not any(item["id"] == target for item in values) or any(item.get("corrects") == target for item in values):
            raise invalid("Choose an existing observation without a later correction.")
        row.update(corrects=target, reason=short(payload.get("reason", ""), "Correction reason", 600, required=True))
    elif "corrects" in payload or "reason" in payload:
        raise invalid("Use the correction action to amend an observation.")
    values.append(row)
    data.pop("review", None)
    return row["id"]


def validate_design(data):
    required = {"objective", "design", "dependentVariables"}
    if not all(data["fields"].get(field) for field in required):
        raise invalid("Enter the objective, design and dependent variables before requesting design review.")


def review_ready(kind, data):
    if kind == "protocol" and not (data.get("steps") and data["fields"].get("purpose")):
        raise invalid("Record a protocol purpose and at least one step before submitting.")
    if kind == "formulation" and data["calculation"]["matchesBatchSize"] is not True:
        raise invalid("Complete the ingredient quantities and reconcile their total with the declared batch size.")


def transition(head, prior, command, actor, at, resolved):
    kind, action = head["kind"], command["action"]
    title, status = prior["title"], prior["status"]
    data = deepcopy(prior["data"])
    role = actor["role"]
    author = actor["id"] == head["author_id"]
    if action == "review":
        submission = data.get("submission", {})
        if (status != "under_review" or role not in {"owner", "reviewer"} or author
                or actor["id"] == submission.get("actorId") or actor["id"] in data.get("editorIds", [])):
            raise APIError(403, "An independent reviewer must decide a submitted revision.")
        decision = command.get("decision")
        if decision not in ("approve", "changes_requested"):
            raise invalid("Choose an approval or a request for changes.")
        review = {"decision": decision, "note": short(command.get("note", ""), "Review note", 1000, required=True),
                  "actor": actor, "reviewedRevision": head["revision"], "recordedAt": at}
        if submission["target"] == "design":
            data["designReview"] = review
            status = "draft"
        else:
            data["review"] = review
            status = "completed" if decision == "approve" or kind == "experiment" else "draft"
        data.pop("submission")
        return title, status, data, {"review": review}

    if role != "owner" and not (role == "researcher" and author):
        raise APIError(403, "Only the author or laboratory owner can change this record.")
    if status in INACTIVE:
        raise APIError(409, "This record is locked while under review or archived.")

    details = {}
    if action == "edit":
        if status not in {"draft", "in_progress"}:
            raise APIError(409, "Reopen the record before editing.")
        patch = command.get("data", {})
        field_patch = object_fields(patch.get("fields", {}), FIELDS[kind])
        plan_changed = kind == "experiment" and (
            any(key not in EXPERIMENT_RESULTS and data["fields"].get(key) != value for key, value in field_patch.items())
            or "protocol" in resolved and resolved["protocol"] != data.get("protocol"))
        if kind == "experiment" and status == "draft":
            plan_changed |= any(key in resolved and resolved[key] != data[key] for key in ("links", "related"))
        if status == "in_progress" and plan_changed:
            raise APIError(409, "The reviewed plan is locked. Record experiment-specific deviations in the results fields.")
        if plan_changed:
            data.pop("designReview", None)
        title = short(command.get("title", title), "Title", 160, required=True)
        data = prepare_changes(kind, data, patch, resolved)
        retained = {link["key"] for link in data["links"]}
        if any(set(item["sourceKeys"]) - retained for item in data.get("observations", [])):
            raise invalid("An observation refers to this attachment. Keep the original evidence link.")
    elif action in {"observe", "correct"}:
        if kind != "experiment" or status not in ({"in_progress", "completed"} if action == "correct" else {"in_progress"}):
            raise APIError(409, "Record observations during an experiment. Corrections are available after completion.")
        details["observationId"] = append_observation(data, command.get("observation"), actor, at, correcting=action == "correct")
    elif action == "submit_design" and kind == "experiment" and status == "draft":
        validate_design(data)
        data["submission"] = {"target": "design", "actorId": actor["id"]}
        status = "under_review"
    elif action == "start" and status == "draft" and kind in {"experiment", "plan", "milestone"}:
        if kind == "experiment":
            validate_design(data)
            if data.get("designReview", {}).get("decision") != "approve":
                raise APIError(409, "Obtain independent design approval before starting this experiment record.")
        status = "in_progress"
    elif action == "complete" and status == "in_progress":
        if kind == "experiment" and not data.get("observations"):
            raise invalid("Record an observed result before marking the experiment complete.")
        status = "completed"
    elif action == "submit" and status == ("completed" if kind == "experiment" else "draft"):
        review_ready(kind, data)
        data["submission"] = {"target": "record", "actorId": actor["id"]}
        status = "under_review"
    elif action == "reopen" and status == "completed":
        data.pop("review", None)
        status = "in_progress" if kind == "experiment" else "draft"
    elif action == "archive":
        status = "archived"
    else:
        raise APIError(409, "That action is unavailable for the current record state.")
    if action in {"edit", "observe", "correct"}:
        editors = data.get("editorIds", [head["author_id"]])
        data["editorIds"] = list(dict.fromkeys([*editors, actor["id"]]))
    return title, status, data, details
