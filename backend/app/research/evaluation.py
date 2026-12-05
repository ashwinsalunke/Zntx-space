import argparse
import asyncio
import json
import re
import statistics
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from pydantic import Field

from ..core import compact_json, sha256
from ..knowledge_graph.model import exact_id, https
from ..ranking import HybridRanker, RankRequest
from ..scientific_report import validate_extraction
from ..statistics_interpretation import candidates as interpretation_candidates
from .engine import candidates
from .evidence import choose, critique, make_evidence, verify_claim
from .plan import Packet, compile_plan, intent_for, normalized_request

TASKS = {"retrieval", "citation", "support", "extraction", "identity", "selection", "numerical",
         "interpretation", "planning", "contradiction", "abstention"}
TYPES = {"correction", "extraction", "entity-annotation", "evidence-qa", "tool-selection", "classification"}
LICENSES = {"CC0-1.0", "CC-BY-4.0", "CC-BY-3.0", "PUBLIC-DOMAIN"}
SPLITS = ("train", "validation", "test")
CRITERIA = {"fromYear": None, "toYear": None, "designs": [], "requireAbstract": False}
PUBLIC_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z", re.I)


class Example(Packet):
    id: str = Field(min_length=1, max_length=100)
    kind: str
    split: str
    origin: str
    sourceGroup: str = Field(min_length=1, max_length=200)
    sourceUrl: str = Field(max_length=1000)
    sourceLicense: str
    approved: bool
    reviewer: str = Field(min_length=1, max_length=100)
    input: dict
    expected: dict


def checked_document(path):
    if path.stat().st_size > 3_000_000:
        raise ValueError("The offline evaluation input exceeds its size limit.")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Expected a versioned JSON dataset.")
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def manifest(dataset, output):
    if not isinstance(dataset.get("version"), str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", dataset["version"]):
        raise ValueError("Choose a version identifier for this approved dataset.")
    buckets, identities, groups, urls, forms = {split: [] for split in SPLITS}, set(), {}, {}, {}
    examples = dataset.get("examples")
    if not isinstance(examples, list) or not 1 <= len(examples) <= 1500:
        raise ValueError("Provide 1–1,500 individually reviewed examples.")
    for raw in examples:
        entry = Example.model_validate(raw)
        url = urlsplit(https(entry.sourceUrl))
        if (entry.kind not in TYPES or entry.split not in SPLITS or entry.origin != "public" or not entry.approved
                or entry.sourceLicense not in LICENSES or not PUBLIC_HOST.fullmatch(url.hostname or "")
                or url.hostname.endswith((".local", ".localhost", ".internal", ".test", ".invalid", ".example", ".onion"))
                or url.query or url.fragment or entry.id in identities or len(canonical(raw)) > 24000):
            raise ValueError(f"Example {entry.id} lacks an eligible source, authorization or unique identity.")
        normalized_url = url.netloc.lower() + url.path.rstrip("/")
        digest = sha256(canonical([entry.kind, entry.input, entry.expected]))
        for mapping, key in ((groups, entry.sourceGroup.casefold()), (urls, normalized_url), (forms, digest)):
            if key in mapping and mapping[key] != entry.split:
                raise ValueError(f"Example {entry.id} shares its source or payload across splits.")
            mapping[key] = entry.split
        identities.add(entry.id)
        buckets[entry.split].append({**entry.model_dump(), "exampleDigest": digest})
    files = {split + ".jsonl": b"".join(canonical(row) + b"\n" for row in sorted(rows, key=lambda row: row["id"]))
             for split, rows in buckets.items()}
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new or empty artifact directory.")
    output.mkdir(parents=True, exist_ok=True)
    description = {"schemaVersion": 1, "version": dataset["version"],
                   "splits": {split: len(rows) for split, rows in buckets.items()},
                   "files": {name: sha256(body) for name, body in files.items()},
                   "sourcePolicy": "Approved public and redistributable examples"}
    for name, body in files.items():
        (output / name).write_bytes(body)
    (output / "manifest.json").write_bytes(canonical(description) + b"\n")
    return description


def evidence_records(rows):
    return [make_evidence(row.get("kind", "document-passage"), row["title"], row["sourceId"], quote=row.get("quote", ""),
                          verification=row.get("verification", "source-matched"), value=row.get("value"),
                          source=row.get("source"), metadata=row.get("metadata"),
                          identifiers=[tuple(pair) for pair in row.get("identifiers", [])]) for row in rows]


async def evaluate_case(case, ranker):
    task, inputs = case["task"], case["input"]
    if task == "retrieval":
        rows = evidence_records(inputs["rows"])
        query = inputs["query"]
        request = RankRequest(workspace="c" * 64, project="d" * 64, query=query, studies=candidates(rows, query), external=False)
        result = await ranker.rank(request, persist_concepts=False)
        ranked = choose(rows, result["ranks"], query, CRITERIA)
        return [row["sourceId"] for row in ranked[:inputs.get("k", 2)] if row["retrieval"]["score"] > 0]
    if task in {"citation", "support", "numerical", "abstention"}:
        return verify_claim(inputs["claim"], evidence_records(inputs["rows"]))["status"]
    if task == "extraction":
        data = validate_extraction(inputs["output"], inputs["textSources"], {})
        return [[row["originalValue"], row["unit"], row["evidence"]["location"]["line"]] for row in data["measurements"]]
    if task == "identity":
        first = exact_id(inputs["kind"], inputs["token"])
        return list(first) if first else None
    if task == "selection":
        options = normalized_request(inputs["request"])
        packet = compile_plan(options, {"molecules": []}, {"mode": "local"}, "project", "a" * 64, "")
        return [step["tool"] for step in packet["steps"]]
    if task == "planning":
        return intent_for(inputs["question"])
    if task == "interpretation":
        return sorted(set(row["metricId"] for row in interpretation_candidates(inputs["result"]).values()))
    if task == "contradiction":
        rows = [{**row, "retrieval": {"score": 1}} for row in evidence_records(inputs["rows"])]
        return sorted(item["code"] for item in critique(rows, {"claims": []}, [])["findings"])
    raise ValueError("Unknown evaluation task.")


async def evaluate(dataset):
    if dataset.get("origin") not in {"synthetic", "public-reference"} or not isinstance(dataset.get("version"), str):
        raise ValueError("Select a versioned synthetic or public-reference dataset.")
    if len({case["id"] for case in dataset["cases"]}) != len(dataset["cases"]) or not 1 <= len(dataset["cases"]) <= 500:
        raise ValueError("Evaluation IDs must be unique and bounded.")
    ranker = HybridRanker(SimpleNamespace(values={}, scientific_directory=Path(".")), None, None)
    results, reciprocal, precision, recall = [], [], [], []
    for case in dataset["cases"]:
        if case["task"] not in TASKS or dataset["origin"] == "public-reference" and not https(case.get("sourceUrl")):
            raise ValueError("An evaluation case has an unsupported task or lacks reference provenance.")
        start = time.perf_counter()
        observed = await evaluate_case(case, ranker)
        expected = case["expected"]
        if case["task"] == "retrieval":
            found = set(observed) & set(expected)
            precision.append(len(found) / max(1, len(observed)))
            recall.append(len(found) / max(1, len(expected)))
            reciprocal.append(next((1 / index for index, key in enumerate(observed, 1) if key in expected), 0))
        results.append({"id": case["id"], "task": case["task"], "expected": expected, "actual": observed,
                        "passed": observed == expected, "elapsedMs": round((time.perf_counter() - start) * 1000, 3)})
    return {"version": dataset["version"], "origin": dataset["origin"], "datasetDigest": sha256(canonical(dataset)),
            "completion": len(results), "passed": sum(item["passed"] for item in results), "cases": results,
            "medianMs": statistics.median(item["elapsedMs"] for item in results), "modelRequests": 0,
            "inputTokens": 0, "outputTokens": 0, "estimatedUsd": 0,
            "retrieval": {"precision": statistics.mean(precision), "recall": statistics.mean(recall),
                          "mrr": statistics.mean(reciprocal)} if reciprocal else None}


def main():
    parser = argparse.ArgumentParser(description="Evaluate evidence sessions or package approved public examples.")
    parser.add_argument("action", choices=("evaluate", "manifest"))
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = checked_document(args.dataset)
    if args.action == "manifest":
        if not args.output:
            parser.error("manifest requires --output")
        result = manifest(data, args.output)
    else:
        result = asyncio.run(evaluate(data))
    print(json.dumps(result, indent=2))
    if args.action == "evaluate" and result["passed"] != result["completion"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
