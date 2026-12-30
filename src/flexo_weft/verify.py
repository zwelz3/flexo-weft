"""Read a mirrored commit back from Flexo and compare it with the local conversion.

Two read paths are compared with what the toolkit gives for the same git commit:

* the SysML v2 API: ``GET /projects/{p}/commits/{c}/elements``;
* SPARQL on Flexo: layer 1's query endpoint of the commit
  (``/orgs/{org}/repos/{p}/locks/Commit.{c}/query`` is what the SysML v2 service uses;
  the branch endpoint ``/orgs/{org}/repos/{p}/branches/{b}/query`` reads the head).

The SPARQL checks also record the points of Weft's OQ7 as they are on this server.
"""

from __future__ import annotations

import json
import random
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from typing import Any

from flexo_weft import convert as conv

SYSML = "https://www.omg.org/spec/SysML#"
ELEMENT = "urn:sysmlv2:element:"
JSON_ANNOTATION = "urn:sysmlv2:annotation:json:"
RDF_NIL = "http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"


def layer1_query(url: str, token: str | None, query: str, timeout: float = 900.0) -> list[dict[str, Any]]:
    """Run a SELECT or ASK query at a layer 1 query endpoint."""
    headers = {
        "Content-Type": "application/sparql-query",
        "Accept": "application/sparql-results+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=query.encode(), method="POST", headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as response:
        result = json.loads(response.read())
    if "boolean" in result:
        return [{"boolean": result["boolean"]}]
    return result["results"]["bindings"]


def compare_api(local: list[dict[str, Any]], remote: list[dict[str, Any]], sample: int = 200, seed: int = 0) -> dict[str, Any]:
    """Compare element sets and a sample of elements key by key."""
    by_local = {e["@id"]: e for e in local}
    by_remote = {e["@id"]: e for e in remote}
    shared = sorted(set(by_local) & set(by_remote))
    rng = random.Random(seed)
    picked = shared if sample <= 0 else rng.sample(shared, min(sample, len(shared)))
    differing: Counter[str] = Counter()
    examples: dict[str, Any] = {}
    identical = 0
    for identifier in picked:
        keys = conv.compare(by_local[identifier], by_remote[identifier])
        if not keys:
            identical += 1
        for key in keys:
            differing[key] += 1
            examples.setdefault(
                key,
                {
                    "element": identifier,
                    "@type": by_local[identifier].get("@type"),
                    "local": by_local[identifier].get(key, "<absent>"),
                    "flexo": by_remote[identifier].get(key, "<absent>"),
                },
            )
    return {
        "local_elements": len(by_local),
        "flexo_elements": len(by_remote),
        "only_local": len(set(by_local) - set(by_remote)),
        "only_flexo": len(set(by_remote) - set(by_local)),
        "sampled": len(picked),
        "sampled_identical": identical,
        "differing_keys": dict(differing.most_common()),
        "examples": examples,
    }


def sparql_checks(endpoint: str, token: str | None, local: list[dict[str, Any]], seed: int = 0) -> dict[str, Any]:
    """Counts and the OQ7 points through SPARQL on one Flexo commit."""
    out: dict[str, Any] = {"endpoint": endpoint}
    q = lambda text: layer1_query(endpoint, token, text)  # noqa: E731
    rows = q(f"SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE {{ ?s a ?t . FILTER(STRSTARTS(STR(?s), '{ELEMENT}')) }}")
    out["typed_elements"] = int(rows[0]["n"]["value"])
    rows = q("SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }")
    out["triples"] = int(rows[0]["n"]["value"])
    rows = q("SELECT (COUNT(DISTINCT ?t) AS ?n) WHERE { ?s a ?t } ")
    out["distinct_types"] = int(rows[0]["n"]["value"])
    rows = q(f"SELECT ?s (COUNT(?t) AS ?n) WHERE {{ ?s a ?t }} GROUP BY ?s HAVING (COUNT(?t) > 1) LIMIT 5")
    out["elements_with_more_than_one_rdf_type"] = len(rows)
    rows = q(f"SELECT (COUNT(*) AS ?n) WHERE {{ ?s ?p <{RDF_NIL}> }}")
    out["null_values_as_rdf_nil"] = int(rows[0]["n"]["value"])
    rows = q(f"SELECT (COUNT(*) AS ?n) WHERE {{ ?s ?p ?o . FILTER(STRSTARTS(STR(?p), '{JSON_ANNOTATION}')) }}")
    out["array_values_as_json_strings"] = int(rows[0]["n"]["value"])
    # Does a query against the commit reach the metaclass hierarchy the seed loads?
    rows = q(
        f"SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE {{ ?s a ?t . ?t <http://www.w3.org/2000/01/rdf-schema#subClassOf>* <{SYSML}Feature> }}"
    )
    out["elements_typed_as_Feature_via_subClassOf"] = int(rows[0]["n"]["value"])
    rows = q("ASK { GRAPH <urn:sysmlv2:vocabulary:sysml-metaclasses> { ?s ?p ?o } }")
    out["metaclass_graph_visible"] = rows[0]["boolean"]
    # One element's triples, for the record.
    rng = random.Random(seed)
    sample = rng.choice([e for e in local if e.get("@type") == "PartUsage"] or local)
    rows = q(f"SELECT ?p ?o WHERE {{ <{ELEMENT}{sample['@id']}> ?p ?o }}")
    out["sample_element"] = {
        "@id": sample["@id"],
        "@type": sample["@type"],
        "triples": len(rows),
        "properties": sorted({r["p"]["value"] for r in rows})[:12],
    }
    return out


def weft_iris(configuration, elements: list[dict[str, Any]], profile: bool) -> dict[str, Any]:
    """Compare the mirrored identifiers with the element IRIs Weft's normative graph mints.

    Weft mints ``{base}element/{id}`` for a project element (under a library package's
    own base for its members) and ``{base}requirement/{short name}`` for a requirement
    with a declared short name (``weft.normative.element_iris``).
    """
    from weft import normative
    from weft import profile as weft_profile
    from weft.configuration import read_configuration

    files = [configuration] + ([weft_profile.CONFIGURATION] if profile else [])
    minted = normative.element_iris(elements, read_configuration(*files))
    by_kind: Counter[str] = Counter()
    mismatched: list[str] = []
    for identifier, iri in minted.items():
        iri = str(iri)
        if "/element/" in iri:
            by_kind["element/{id}"] += 1
            if not iri.endswith("/element/" + identifier):
                mismatched.append(identifier)
        elif "/requirement/" in iri:
            by_kind["requirement/{short name}"] += 1
        else:
            by_kind["other"] += 1
    return {
        "minted": len(minted),
        "by_kind": dict(by_kind),
        "element_iris_not_ending_in_the_mirrored_id": len(mismatched),
        "sample": {i: str(minted[i]) for i in sorted(minted)[:3]},
    }
