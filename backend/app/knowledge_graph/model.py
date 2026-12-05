import math
import re
import unicodedata
from urllib.parse import urlsplit

from ..core import compact_json, sha256

VERSION = "1.0.0"
MAX_ENTITIES = 480
MAX_EDGES = 500
MAX_EVIDENCE = 640
MAX_ALIASES = 960
KINDS = frozenset({
    "drug", "compound", "disease", "phenotype", "gene", "protein", "target", "excipient", "formulation",
    "paper", "trial", "method", "measurement", "statistic", "study", "outcome", "class", "claim", "dataset", "document",
})
RELATIONS = {
    "targets": ({"compound", "drug"}, {"protein", "target"}),
    "reported-indication": ({"drug", "compound", "formulation"}, {"disease", "phenotype"}),
    "chemical-class": ({"drug", "compound", "excipient"}, {"class"}),
    "contains-excipient": ({"formulation"}, {"excipient"}),
    "reports-measurement": ({"paper", "trial", "study", "dataset", "document"}, {"measurement"}),
    "investigates": ({"trial"}, {"drug", "compound", "formulation"}),
    "evaluates-outcome": ({"study", "trial", "paper"}, {"outcome"}),
    "uses-dataset": ({"statistic"}, {"dataset"}),
    "reported-activity": ({"compound", "drug"}, {"measurement", "outcome"}),
    "claim-evidence": ({"paper", "study", "trial"}, {"claim"}),
    "reports-method": ({"paper", "study", "trial"}, {"method"}),
    "cites": ({"paper"}, {"paper"}),
    "encoded-protein": ({"gene"}, {"protein"}),
}
ID_TYPES = {
    "inchi": (r"[A-Z]{14}-[A-Z]{10}-[A-Z]", {"compound", "drug", "excipient"}),
    "pubchem": (r"[1-9][0-9]{0,11}", {"compound", "drug", "excipient"}),
    "chembl": (r"CHEMBL[1-9][0-9]{0,11}", {"compound", "drug", "excipient", "target"}),
    "chebi": (r"CHEBI:[1-9][0-9]{0,11}", {"compound", "drug", "excipient", "class"}),
    "mesh": (r"[DC][0-9]{6,12}", {"disease", "phenotype", "drug", "compound", "excipient", "class", "outcome", "method"}),
    "uniprot": (r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-[1-9][0-9]*)?",
               {"protein", "target"}),
    "ncbigene": (r"[1-9][0-9]{0,11}", {"gene"}),
    "pdb": (r"(?:[0-9][A-Z0-9]{3}|PDB_[A-Z0-9]{8})", {"protein", "target"}),
    "nct": (r"NCT[0-9]{8}", {"trial"}),
    "doi": (r"10\.[0-9]{4,9}/[^\s<>\x00-\x1f]{1,185}", {"paper", "dataset", "study"}),
    "pmid": (r"[1-9][0-9]{0,11}", {"paper", "study"}),
    "pmcid": (r"PMC[1-9][0-9]{0,11}", {"paper", "study"}),
    "record": (r"[A-Z0-9._-]{1,64}", {"claim", "formulation", "study", "dataset", "outcome", "method", "measurement", "statistic", "class"}),
}
ID_PREFIX = {"inchikey": "inchi", "cid": "pubchem", "ncbigene": "ncbigene", "geneid": "ncbigene"}
ID_LINKS = {
    "pubchem": "https://pubchem.ncbi.nlm.nih.gov/compound/", "chembl": "https://www.ebi.ac.uk/chembl/explore/compound/",
    "chebi": "https://www.ebi.ac.uk/chebi/searchId.do?chebiId=", "mesh": "https://id.nlm.nih.gov/mesh/",
    "uniprot": "https://www.uniprot.org/uniprotkb/", "ncbigene": "https://www.ncbi.nlm.nih.gov/gene/",
    "pdb": "https://www.rcsb.org/structure/", "nct": "https://clinicaltrials.gov/study/", "doi": "https://doi.org/",
    "pmid": "https://pubmed.ncbi.nlm.nih.gov/", "pmcid": "https://pmc.ncbi.nlm.nih.gov/articles/",
}
DATA_KINDS = {"observed", "calculated", "predicted", "proposed", "externally-curated"}


def clean(value, length=180):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(char if char.isprintable() else " " for char in value).split())[:length]


def normalized(value):
    # Keep scientific punctuation and stereochemical signs in the canonical identity.
    return unicodedata.normalize("NFC", clean(value, 720)).casefold()


def digest(*parts):
    return sha256(compact_json(parts))


def https(value):
    if not isinstance(value, str) or not value or len(value) > 1000:
        return ""
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and parsed.hostname and parsed.username is None and parsed.password is None
                and "\\" not in value and all(char.isprintable() and not char.isspace() for char in value)):
            return value
    except ValueError:
        pass
    return ""


def exact_id(kind, token):
    value = clean(token, 210)
    bare = re.sub(r"^https://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    if bare.startswith("10."):
        scheme, identifier = "doi", bare
    else:
        scheme, sep, identifier = value.partition(":")
        if not sep:
            return None
        scheme = ID_PREFIX.get(scheme.casefold(), scheme.casefold())
        if scheme == "chebi" and not identifier.upper().startswith("CHEBI:"):
            identifier = "CHEBI:" + identifier
    identifier = identifier.lower() if scheme == "doi" else identifier.upper()
    pattern, kinds = ID_TYPES.get(scheme, ("", ()))
    return (scheme, identifier) if kind in kinds and re.fullmatch(pattern, identifier) else None


def record_link(namespace, identifier, kind):
    if namespace == "chembl" and kind == "target":
        return "https://www.ebi.ac.uk/chembl/explore/target/" + identifier
    return ID_LINKS.get(namespace, "") + identifier if namespace in ID_LINKS else ""


def valid_pair(subject_kind, relation, object_kind):
    types = RELATIONS.get(relation)
    return bool(types and subject_kind in types[0] and object_kind in types[1])


def finite_number(value):
    return type(value) in (int, float) and abs(value) <= 1.7976931348623157e308 and math.isfinite(value)


class GraphBuilder:
    def __init__(self, *, kinds=KINDS, relations=RELATIONS):
        self.kinds = kinds
        self.relations = relations
        self.nodes = {}
        self.names = {}
        self.edges = {}
        self.sources = {}
        self.crosswalk = {}
        self.warnings = []
        self.omitted = 0

    def warn(self, message):
        if message not in self.warnings and len(self.warnings) < 16:
            self.warnings.append(message)

    def add_node(self, kind, label, anchor, *, primary=None, identifiers=(), aliases=(), qualifier="", attributes=None,
                 validated_crosswalk=False):
        label, qualifier = clean(label), clean(qualifier)
        if kind not in self.kinds or not label or not anchor:
            return None
        distinguishing = normalized(qualifier)
        canonical = self.crosswalk.get((kind, primary, distinguishing)) if primary and not validated_crosswalk else None
        identity = canonical or digest(VERSION, kind, primary or ("source", anchor), distinguishing)
        if identity not in self.nodes:
            if len(self.nodes) >= MAX_ENTITIES:
                self.omitted += 1
                return None
            self.nodes[identity] = {"id": identity, "kind": kind, "label": label, "qualifier": qualifier,
                                    "attributes": attributes or {}}
        all_ids = [primary, *identifiers] if primary else identifiers
        for scheme, identifier in filter(None, all_ids):
            self.add_name(identity, scheme, identifier, kind)
            if validated_crosswalk:
                key = (kind, (scheme, identifier), distinguishing)
                if key not in self.crosswalk:
                    self.crosswalk[key] = identity
                elif self.crosswalk[key] != identity:
                    self.crosswalk[key] = None
                    self.warn("Conflicting validated identifiers were kept as distinct structures.")
        for alias in [label, *aliases][:12]:
            if alias := clean(alias):
                self.add_name(identity, "alias", alias, kind)
        return identity

    def add_name(self, entity, scheme, value, kind):
        key = (entity, scheme, normalized(value) if scheme == "alias" else value)
        if key not in self.names and len(self.names) < MAX_ALIASES:
            self.names[key] = {"entity": entity, "namespace": scheme, "value": value, "normalized": key[2],
                               "url": record_link(scheme, value, kind)}

    def add_edge(self, subject, relation, object_, evidence, *, polarity="supports", category="observed", method="linked-record",
                 status="source-matched", context=None):
        left, right = self.nodes.get(subject), self.nodes.get(object_)
        pair = self.relations.get(relation)
        if (not left or not right or subject == object_ or not pair or left["kind"] not in pair[0] or right["kind"] not in pair[1]
                or not evidence.get("sourceId") or category not in DATA_KINDS or polarity not in {"supports", "contradicts"}):
            self.omitted += 1
            return
        details = context or {}
        identity = digest(VERSION, subject, relation, object_)
        proof = digest(identity, evidence, method, polarity, category, details)
        if ((identity not in self.edges and len(self.edges) >= MAX_EDGES)
                or (proof not in self.sources and len(self.sources) >= MAX_EVIDENCE)):
            self.omitted += 1
            return
        self.edges.setdefault(identity, {"id": identity, "subject": subject, "predicate": relation, "object": object_})
        self.sources.setdefault(proof, {"id": proof, "edge": identity, "polarity": polarity, "category": category,
                                        "method": method, "status": status, "context": details, "source": evidence})

    def data(self):
        return {"entities": sorted(self.nodes.values(), key=lambda row: row["id"]),
                "names": sorted(self.names.values(), key=lambda row: (row["entity"], row["namespace"], row["normalized"])),
                "edges": sorted(self.edges.values(), key=lambda row: row["id"]),
                "evidence": sorted(self.sources.values(), key=lambda row: row["id"]),
                "warnings": self.warnings, "omitted": self.omitted}
