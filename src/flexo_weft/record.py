"""What the mirror records: which git commit each Flexo commit mirrors, and the state of each branch.

The record is a JSON file in the git directory of the checkout (so it is never
committed), one per Flexo server and project:
``<git common dir>/flexo-weft/<host>_<port>/<project>.json``. Beside it,
``<project>/<branch>.digests.json.gz`` holds a digest of every element of the state the
branch's head holds, so that the next commit sends only the elements that changed.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def flexo_id(name: str) -> str:
    """A Flexo identifier (``[A-Za-z0-9_-]+``) for a git branch name or a project name.

    Each run of other characters becomes one ``-``; ``feature/x`` becomes ``feature-x``.
    """
    found = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")
    if not found:
        raise ValueError(f"{name!r} has no character a Flexo identifier allows")
    return found


def project_id_from_base(base: str) -> str:
    """The default Flexo project id of a Weft project: the path of its IRI base, as an id.

    ``https://example.org/sewol/models/`` gives ``sewol-models``.
    """
    path = urllib.parse.urlsplit(base).path.strip("/")
    return flexo_id(path or urllib.parse.urlsplit(base).netloc)


def server_key(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return flexo_id(f"{parts.hostname or 'local'}_{parts.port or ''}{parts.path}")


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


@dataclass
class Record:
    """The mirror's record for one project on one server."""

    path: Path
    server: str
    project: str
    branches: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, directory: Path, server: str, project: str) -> Record:
        path = directory / server_key(server) / f"{project}.json"
        if path.exists():
            data = json.loads(path.read_text())
            return cls(path, data["server"], data["project"], data.get("branches", {}))
        return cls(path, server, project)

    def save(self) -> None:
        data = {"server": self.server, "project": self.project, "branches": self.branches}
        _write_atomic(self.path, (json.dumps(data, indent=2) + "\n").encode())

    def branch(self, name: str) -> dict[str, Any]:
        return self.branches.setdefault(name, {"commits": []})

    def mirrored(self, branch: str, commit: str) -> dict[str, Any] | None:
        """The entry of ``commit`` on ``branch``, or ``None`` when it is not mirrored there."""
        for entry in self.branches.get(branch, {}).get("commits", []):
            if entry["git"] == commit:
                return entry
        return None

    def head(self, branch: str) -> dict[str, Any] | None:
        commits = self.branches.get(branch, {}).get("commits", [])
        return commits[-1] if commits else None

    def add(self, branch: str, entry: dict[str, Any]) -> None:
        self.branch(branch)["commits"].append(entry)
        self.save()

    # Digests of the state at each branch head

    def digest_path(self, branch: str) -> Path:
        return self.path.with_suffix("") / f"{branch}.digests.json.gz"

    def load_digests(self, branch: str) -> dict[str, Any] | None:
        path = self.digest_path(branch)
        if not path.exists():
            return None
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)

    def save_digests(self, branch: str, flexo_commit: str, digests: dict[str, str], **extra: Any) -> None:
        data = {"flexo": flexo_commit, "digests": digests, **extra}
        _write_atomic(
            self.digest_path(branch),
            gzip.compress(json.dumps(data, separators=(",", ":")).encode(), compresslevel=5),
        )
