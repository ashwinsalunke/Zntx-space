"""Compare graph output with annotated fixtures and time bounded Python operations."""
import json
import math
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from backend.app.knowledge_graph.extract import build_graph
from backend.app.knowledge_graph.model import GraphBuilder
from backend.app.knowledge_graph.query import GraphView
from backend.tests.test_knowledge_graph import FIXTURES, fixture


def precision_recall(actual, expected):
    found, gold = Counter(actual), Counter(expected)
    correct = sum((found & gold).values())
    return {"correct": correct, "returned": sum(found.values()), "annotated": sum(gold.values()),
            "precision": correct / max(1, sum(found.values())), "recall": correct / max(1, sum(gold.values()))}


def grade(name, gold):
    document = fixture(name)
    graph = GraphView(build_graph({"id": "fixture-report", "result": {}}, [document]).data())
    proof_rows = []
    for key, edge in graph.edges.items():
        left = graph.entities[edge["subject"]]["label"]
        right = graph.entities[edge["object"]]["label"]
        for proof in graph.evidence[key]:
            location = proof["source"]["location"]
            assert proof["source"]["documentId"] == document["id"] and location["sha256"] == document["result"]["source"]["sha256"]
            proof_rows.append((location["line"], left, edge["predicate"], right, proof["polarity"]))
    nodes = [(row["kind"], row["label"]) for row in graph.entities.values()]
    typed = set(record[1:4] for record in proof_rows)
    evidence = precision_recall(proof_rows, map(tuple, gold["evidence"]))
    resolution = sum(any(graph.entities[key]["label"] == label
                         and any(row["namespace"] == namespace and row["value"] == value for row in graph.names[key])
                         for key in graph.named(value)) for namespace, value, label in gold["resolution"])
    duplicates = sum(sum(row["label"] == label for row in graph.entities.values()) == count for label, count in gold["duplicates"])
    unsupported = sum(not any(row[0] == line for row in proof_rows) for line in gold["unsupportedLines"])
    result = {"entities": precision_recall(nodes, map(tuple, gold["entities"])),
              "relationships": precision_recall(typed, {tuple(row[1:4]) for row in gold["evidence"]}), "evidence": evidence,
              "resolution": [resolution, len(gold["resolution"])], "duplicates": [duplicates, len(gold["duplicates"])],
              "unsupportedRejected": [unsupported, len(gold["unsupportedLines"])]}
    assert all(result[key]["precision"] == result[key]["recall"] == 1 for key in ("entities", "relationships", "evidence")), result
    assert all(result[key][0] == result[key][1] for key in ("resolution", "duplicates", "unsupportedRejected")), result
    return result


def stress():
    builder = GraphBuilder()
    nodes = [builder.add_node("paper", f"Calibration record {index}", f"record-{index}", aliases=[f"OPT-{index}"])
             for index in range(420)]
    for index in range(419):
        builder.add_edge(nodes[index], "cites", nodes[(index + 1) % 420], {"sourceId": nodes[index]})
        if index % 7 == 0:
            builder.add_edge(nodes[index], "cites", nodes[(index + 17) % 420], {"sourceId": nodes[index]})
    return builder.data(), nodes


def timed(callback):
    begin = time.perf_counter()
    callback()
    return (time.perf_counter() - begin) * 1000


def distribution(values):
    ordered = sorted(values)
    return {"runs": len(ordered), "medianMs": round(statistics.median(ordered), 3),
            "p95Ms": round(ordered[math.ceil(.95 * len(ordered)) - 1], 3)}


def main():
    gold = json.loads((FIXTURES / "gold.json").read_text())
    accuracy = {name: grade(name, labels) for name, labels in gold.items()}
    packet, nodes = stress()
    graph = GraphView(packet)
    resolve = lambda: graph.named("OPT-219")
    retrieve = lambda: graph.pathways(nodes[0], 3)
    assert resolve()[0] == nodes[219] and retrieve()
    with ThreadPoolExecutor(max_workers=8) as executor:
        concurrent = list(executor.map(lambda _work: timed(retrieve), range(128)))
    print(json.dumps({"accuracy": accuracy, "stress": {"nodes": len(nodes), "edges": len(packet["edges"])},
                      "construction": distribution([timed(lambda: GraphView(stress()[0])) for _ in range(40)]),
                      "entityResolution": distribution([timed(resolve) for _ in range(100)]),
                      "threeHopRetrieval": distribution([timed(retrieve) for _ in range(160)]),
                      "eightWayThreeHopRetrieval": distribution(concurrent), "externalRequests": 0}, indent=2))


if __name__ == "__main__":
    main()
