"""Conversion of a project's sources to SysML v2 API JSON, and the change between two states.

The conversion is the toolkit's (the ``sysmlv2`` bindings Weft builds: the commit Weft
decision 0002 pins with the patch series of decision 0011), over the sources named as
:mod:`flexo_weft.sources` names them, resolved against the standard library. ``full``
is the toolkit's full interchange JSON, the JSON Weft derives its normative graph from,
so the mirror holds the same elements as Weft's graph. ``compact`` is the toolkit's
compact JSON: the same identifiers, without the implied elements and derived properties,
about a seventh of the size.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flexo_weft.sources import Sources

Element = dict[str, Any]
FORMATS = ("full", "compact")


class ConversionError(Exception):
    """The toolkit cannot convert the sources."""


def convert(sources: Sources, library: Path, form: str = "full") -> list[Element]:
    """Return the elements of ``sources`` as SysML v2 API JSON objects.

    Raises:
        ConversionError: A source does not parse, the library cannot be loaded, or
            ``form`` is not one of :data:`FORMATS`.
    """
    if form not in FORMATS:
        raise ConversionError(f"unknown JSON form {form!r}; use one of {FORMATS}")
    import sysmlv2

    try:
        session = sysmlv2.Session.from_sources(sources.all())
        session.load_library(str(library))
        text = session.to_full_json() if form == "full" else session.to_compact_json()
    except sysmlv2.Error as error:
        raise ConversionError(str(error)) from error
    return json.loads(text)


def canonical(element: Mapping[str, Any]) -> str:
    """The element as JSON with sorted keys and no spaces, the form its digest is taken of."""
    return json.dumps(element, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(element: Mapping[str, Any]) -> str:
    """A short digest of the element's canonical JSON."""
    return hashlib.blake2b(canonical(element).encode("utf-8"), digest_size=12).hexdigest()


def digests(elements: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Each element's digest, by its ``@id``."""
    return {element["@id"]: digest(element) for element in elements}


@dataclass(frozen=True)
class Delta:
    """What changes between two states of a model."""

    upserts: list[Element]
    """The elements added or changed, in the order of the new state."""
    deletes: list[str]
    """The ``@id`` of each element removed, sorted."""

    @property
    def empty(self) -> bool:
        return not self.upserts and not self.deletes


def delta(previous: Mapping[str, str], elements: list[Element]) -> Delta:
    """Return the change from a state given as digests by ``@id`` to ``elements``."""
    seen: set[str] = set()
    upserts: list[Element] = []
    for element in elements:
        identifier = element["@id"]
        seen.add(identifier)
        if previous.get(identifier) != digest(element):
            upserts.append(element)
    deletes = sorted(set(previous) - seen)
    return Delta(upserts, deletes)


def changes(delta: Delta) -> list[dict[str, Any]]:
    """The ``change`` list of a SysML v2 API commit request for ``delta``.

    A changed or added element is a ``DataVersion`` whose payload is the element; a
    removed one is a ``DataVersion`` with a ``null`` payload.
    """
    found: list[dict[str, Any]] = [
        {"@type": "DataVersion", "identity": {"@id": e["@id"]}, "payload": e}
        for e in delta.upserts
    ]
    found += [
        {"@type": "DataVersion", "identity": {"@id": i}, "payload": None} for i in delta.deletes
    ]
    return found


def normalized(value: Any) -> Any:
    """``value`` in the form Flexo's API returns it, for comparing a read-back element.

    Flexo stores a JSON number as ``xsd:decimal`` and reads one array value back as the
    array it stored in its JSON string, so only integers written as decimals differ.
    """
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        return [normalized(v) for v in value]
    if isinstance(value, dict):
        return {k: normalized(v) for k, v in value.items()}
    return value


def compare(local: Element, remote: Element) -> list[str]:
    """The keys whose values differ between a converted element and its read-back form."""
    keys = sorted(set(local) | set(remote))
    return [k for k in keys if normalized(local.get(k, KeyError)) != normalized(remote.get(k, KeyError))]
