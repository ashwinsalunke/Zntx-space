import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .limits import ScienceError

MISSING = {"", "na", "n/a", "null"}
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
MAX_ABS_VALUE = 1e90
SPEC_FIELDS = {"method", "columns", "filters", "missing", "units", "options"}


def require(condition, message):
    if not condition:
        raise ScienceError(message)


@dataclass
class Dataset:
    frame: pd.DataFrame
    spec: dict
    source_kind: str
    initial_rows: int

    @classmethod
    def load(cls, packet):
        headers, rows, spec = (packet.get(key) for key in ("headers", "rows", "spec"))
        source_kind = packet.get("sourceKind")
        require(isinstance(headers, list) and 1 <= len(headers) <= 24
                and all(isinstance(key, str) and 0 < len(key) <= 100 for key in headers)
                and len(set(headers)) == len(headers), "The dataset needs unique column headers.")
        require(isinstance(rows, list) and 1 <= len(rows) <= 5000 and len(rows) * len(headers) <= 80_000
                and all(isinstance(row, list) and len(row) == len(headers)
                        and all(isinstance(cell, str) and len(cell) <= 2200 for cell in row) for row in rows),
                "The dataset has invalid rows or exceeds the analysis limit.")
        require(isinstance(spec, dict) and not set(spec) - SPEC_FIELDS and isinstance(spec.get("method"), str)
                and source_kind in ("upload", "document"), "Choose a valid statistical analysis.")
        columns, filters, units, options = (spec.get(key, default) for key, default in
                                            (("columns", {}), ("filters", []), ("units", {}), ("options", {})))
        require(isinstance(columns, dict) and len(columns) <= 12
                and all(isinstance(key, str) and isinstance(value, str) and value in headers for key, value in columns.items())
                and len(columns.values()) == len(set(columns.values())), "Map each field to a distinct dataset column.")
        require(isinstance(filters, list) and len(filters) <= 4 and all(isinstance(rule, dict)
                and set(rule) == {"column", "value"} and isinstance(rule["column"], str) and rule["column"] in headers
                and isinstance(rule["value"], str) and len(rule["value"]) <= 2000 for rule in filters),
                "Use up to four exact column filters.")
        require(isinstance(units, dict) and set(units) <= {"x", "y"} and all(isinstance(value, str) and len(value) <= 50
                and all(character.isprintable() for character in value) for value in units.values()), "Enter valid units.")
        require(isinstance(options, dict) and len(options) <= 12 and spec.get("missing", "error") in ("error", "drop"),
                "Choose a valid missing-data policy and method options.")
        frame = pd.DataFrame(rows, columns=headers, dtype="string")
        for rule in filters:
            frame = frame.loc[frame[rule["column"]].str.strip().eq(rule["value"].strip())]
        require(len(frame) > 0, "No rows match the selected filters.")
        canonical = {"method": spec["method"], "columns": columns, "filters": filters, "units": units,
                     "options": options, "missing": spec.get("missing", "error")}
        return cls(frame, canonical, source_kind, len(rows))

    def columns(self, required, optional=()):
        mapping = self.spec["columns"]
        require(set(required) <= set(mapping) <= set(required) | set(optional),
                "Map all fields required by the selected method.")
        return mapping

    def prepare(self, numeric, labels=(), optional=(), *, selected=None):
        mapping = self.columns((*numeric, *labels), optional)
        selected = self.frame if selected is None else selected
        require(len(selected) > 0, "The analysis needs selected observations.")
        chosen = selected[list(mapping.values())].rename(columns={value: key for key, value in mapping.items()})
        for role in chosen.columns:
            chosen[role] = chosen[role].str.strip()
        needed = chosen[[*numeric, *labels]]
        missing = needed.apply(lambda series: series.str.casefold().isin(MISSING)).any(axis=1)
        dropped = [int(index) for index in chosen.index[missing]]
        if dropped:
            require(self.spec["missing"] == "drop", "Required values are missing. Select complete-case exclusion or correct the dataset.")
            chosen = chosen.loc[~missing].copy()
        require(len(chosen) > 0, "No complete observations remain.")
        for role in numeric:
            chosen[role] = numbers(chosen[role], role)
        return chosen, {
            "inputRows": self.initial_rows, "filteredRows": self.initial_rows - len(self.frame),
            "usedRows": [int(i) for i in chosen.index], "missingRows": dropped, "missingPolicy": self.spec["missing"],
        }

    def options(self, *allowed):
        opts = self.spec["options"]
        require(not set(opts) - set(allowed), "The analysis contains an option this method does not support.")
        return opts

    def unit(self, axis, frame):
        entered = self.spec["units"].get(axis, "").strip()
        column = axis + "_unit"
        if axis == "y" and column not in self.frame and "unit" in self.frame:
            column = "unit"
        if column not in self.frame:
            return entered
        values = set(self.frame.loc[frame.index, column].str.strip())
        require(len(values) == 1, "Filter the dataset to one unit per variable.")
        declared = next(iter(values))
        require(not (entered and declared and entered != declared), "An entered unit conflicts with the dataset unit.")
        return declared or entered

    def confirm_scope(self, frame):
        if self.source_kind == "document":
            for column in ("metric", "conditions"):
                require(self.frame.loc[frame.index, column].nunique() == 1,
                        "Filter the imported measurements to one metric and one study condition.")


def numbers(series, field):
    require(bool(series.str.fullmatch(NUMBER).all()), f"The {field} field contains nonnumeric values.")
    # Use round-trip float parsing and distinguish literal zeros from underflow.
    values = series.to_numpy(dtype=float)
    tiny = series.iloc[np.flatnonzero(np.abs(values) < 1e-90)]
    require(not any(re.search(r"[1-9]", cell.lower().split("e")[0]) for cell in tiny),
            f"The {field} field contains a nonzero value below 1e-90. Rescale the data and units.")
    require(bool(np.isfinite(values).all() and (np.abs(values) <= MAX_ABS_VALUE).all()),
            f"The {field} field contains values outside the supported numeric range.")
    return values


def option_number(options, key, default=None):
    if key not in options:
        return default
    value = options[key]
    require(type(value) in (float, int) and abs(value) <= MAX_ABS_VALUE and np.isfinite(float(value)),
            "A method option must be a finite number in the supported range.")
    return float(value)
