import re
from collections import defaultdict, deque

from ..core import APIError
from .model import KINDS, RELATIONS, normalized

REVIEWS = {"needs-review", "source-matched", "verified", "rejected"}
PAGE = 24
FRONTIER = 10
DISPLAY_NODES = 44
DISPLAY_EDGES = 60


class GraphView:
    def __init__(self, packet):
        self.entities = {row["id"]: row for row in packet["entities"]}
        self.names = defaultdict(list)
        self.evidence = defaultdict(list)
        self.edges = {}
        self.adjacent = defaultdict(list)
        for row in packet["names"]:
            self.names[row["entity"]].append(row)
        for row in packet["evidence"]:
            self.evidence[row["edge"]].append(row)
        for source in sorted(packet["edges"], key=lambda row: (row["predicate"], row["id"])):
            edge = self.edge_summary(source)
            self.edges[edge["id"]] = edge
            for key in ("subject", "object"):
                self.adjacent[edge[key]].append(edge)

    def edge_summary(self, edge):
        records = self.evidence[edge["id"]]
        support = sum(row["polarity"] == "supports" for row in records)
        matched = any(row["status"] == "source-matched" for row in records)
        state = edge.get("decision") or ("source-matched" if matched else "needs-review")
        if state == "pending":
            state = "needs-review"
        accepted = state in {"source-matched", "verified"}
        established = accepted and any(
            row["polarity"] == "supports" and row["category"] in {"observed", "calculated", "externally-curated"}
            and (row["status"] == "source-matched" or state == "verified") for row in records
        )
        return {**edge, "review": state, "supports": support, "contradicts": len(records) - support,
                "established": established, "categories": sorted({row["category"] for row in records})}

    def entity(self, identity, *, detail=False):
        record = self.entities.get(identity)
        if not record:
            raise APIError(404, "This entity is unavailable in the selected graph version.")
        node = {key: record[key] for key in ("id", "kind", "label", "qualifier")}
        if detail:
            names = sorted(self.names[identity], key=lambda name: (name["namespace"], name["normalized"]))
            node.update(attributes=record["attributes"], names=names[:28], degree=len(self.adjacent[identity]))
        return node

    def named(self, query="", kind=""):
        terms = normalized(query)
        matches = []
        for entity in self.entities.values():
            if kind and kind != entity["kind"]:
                continue
            label = normalized(entity["label"])
            aliases = [normalized(row["value"]) for row in self.names[entity["id"]]]
            options = [label, normalized(entity["qualifier"]), *aliases]
            if not terms or terms in " ".join(options) or all(any(word in term for term in options) for word in terms.split()):
                score = 0 if terms and terms in options else 1 if terms and any(value.startswith(terms) for value in options) else 2
                matches.append((score, label, entity["id"]))
        return [row[2] for row in sorted(matches)]

    def seeds(self, query, kind=""):
        direct = self.named(query, kind)
        if direct or not query:
            return direct
        text = normalized(query)
        keys = []
        for identity, entity in self.entities.items():
            if kind and entity["kind"] != kind:
                continue
            options = [normalized(entity["label"]), *(normalized(row["value"]) for row in self.names[identity])]
            match = max((len(term) for term in options if len(term) >= 3 and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text)),
                        default=0)
            if match:
                keys.append((-match, normalized(entity["label"]), identity))
        return [row[2] for row in sorted(keys)]

    def neighbors(self, root, depth, *, predicate="", review="", established=False, allowed=None):
        self.entity(root)
        queue = deque([(root, ())])
        seen = {root}
        shown = {}
        walks = []
        clipped = False
        while queue:
            identity, path = queue.popleft()
            if len(path) >= depth:
                continue
            edges = [edge for edge in self.adjacent[identity]
                     if (allowed is None or edge["id"] in allowed)
                     and (not predicate or edge["predicate"] == predicate)
                     and (not review or edge["review"] == review)
                     and (not established or edge["established"] and not edge["contradicts"])]
            edges.sort(key=lambda row: (not row["established"], row["predicate"], row["id"]))
            clipped |= len(edges) > FRONTIER
            for edge in edges[:FRONTIER]:
                other = edge["object"] if edge["subject"] == identity else edge["subject"]
                if len(shown) >= DISPLAY_EDGES or other not in seen and len(seen) >= DISPLAY_NODES:
                    clipped = True
                    continue
                shown[edge["id"]] = edge
                if other in seen:
                    continue
                seen.add(other)
                walk = (*path, edge["id"])
                walks.append({"nodes": [root, *self.path_nodes(root, walk)], "edges": list(walk), "inferred": len(walk) > 1})
                queue.append((other, walk))
        return {"root": root, "nodes": [self.entity(identity) for identity in sorted(seen)],
                "edges": list(shown.values()), "paths": walks[:24], "truncated": clipped}

    def path_nodes(self, root, edges):
        for key in edges:
            edge = self.edges[key]
            root = edge["object"] if edge["subject"] == root else edge["subject"]
            yield root

    def explore(self, filters):
        names = self.named(filters["q"], filters["kind"])
        start = filters["page"] * PAGE
        root = filters["root"] or next(iter(names), None)
        if not filters["root"] and not filters["q"] and names:
            root = max(names, key=lambda item: sum(
                (not filters["predicate"] or edge["predicate"] == filters["predicate"])
                and (not filters["review"] or edge["review"] == filters["review"]) for edge in self.adjacent[item]
            ))
        selection = {"root": None, "nodes": [], "edges": [], "paths": [], "truncated": False}
        if root:
            selection = self.neighbors(root, filters["depth"], predicate=filters["predicate"], review=filters["review"])
        return {**selection, "matches": [self.entity(identity) for identity in names[start:start + PAGE]], "total": len(names),
                "page": filters["page"], "pageSize": PAGE}

    def edge(self, identity):
        edge = self.edges.get(identity)
        if not edge:
            raise APIError(404, "This relationship is unavailable in the selected graph version.")
        return edge

    def memory_edges(self, selected):
        return {identity for identity in selected if identity in self.edges and self.edges[identity]["review"] == "verified"
                and self.edges[identity]["established"] and not self.edges[identity]["contradicts"]}

    def pathways(self, root, depth, predicate="", allowed=None):
        if allowed is not None and not allowed:
            return []
        traversed = self.neighbors(root, depth, established=True, predicate=predicate, allowed=allowed)
        paths = []
        for path in traversed["paths"][:10]:
            steps = []
            for edge_id in path["edges"]:
                edge = self.edges[edge_id]
                supporting = [row for row in self.evidence[edge_id]
                              if row["polarity"] == "supports" and row["category"] in {"observed", "calculated", "externally-curated"}
                              and (row["status"] == "source-matched" or edge["review"] == "verified")]
                steps.append({"edge": edge_id, "predicate": edge["predicate"],
                              "subject": self.entity(edge["subject"]), "object": self.entity(edge["object"]),
                              "evidence": sorted(supporting, key=lambda row: row["id"])[:2]})
            paths.append({**path, "steps": steps})
        return paths


def filters(params):
    def bound(name, default, maximum):
        value = str(params.get(name, default))
        if not value.isascii() or not value.isdecimal() or len(value) > 3 or int(value) > maximum:
            raise APIError(422, "Choose a valid graph depth and page.")
        return int(value)

    kind, predicate, review = (params.get(key, "") for key in ("kind", "predicate", "review"))
    query, root = (params.get(key, "") for key in ("q", "root"))
    if (not all(isinstance(value, str) for value in (kind, predicate, review, query, root))
            or kind and kind not in KINDS or predicate and predicate not in RELATIONS
            or review and review not in REVIEWS or len(query) > 220):
        raise APIError(422, "Choose a valid graph filter or a shorter search.")
    return {"kind": kind, "predicate": predicate, "review": review, "q": query, "root": root,
            "depth": bound("depth", 1, 3), "page": bound("page", 0, 40)}
