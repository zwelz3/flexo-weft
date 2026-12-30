"""A small client for the SysML v2 API that flexo-sysmlv2 serves, and for Flexo's SPARQL.

Only the standard library is used. Each request may carry a bearer token; the local
stack's SysML v2 service adds its own token when a request has none.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

TIMEOUT = 4 * 3600.0  # above the stack's FLEXO_DEFAULT_TIMEOUT; a large first commit takes over 30 minutes
"""Seconds a request may take; a commit of a large model takes minutes."""


class FlexoError(Exception):
    """A request to Flexo failed."""

    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class Client:
    """The SysML v2 API at ``base`` (for example ``http://127.0.0.1:9083``)."""

    base: str
    token: str | None = None
    timeout: float = TIMEOUT

    def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        query: dict[str, str] | None = None,
        accept: str = "application/json",
    ) -> Any:
        url = self.base.rstrip("/") + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = None
        headers = {"Accept": accept}
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            text = error.read().decode("utf-8", "replace")
            first = text.strip().splitlines()[0] if text.strip() else ""
            raise FlexoError(
                f"{method} {path}: HTTP {error.code} {first[:300]}", error.code, text
            ) from error
        except urllib.error.URLError as error:
            raise FlexoError(f"{method} {url}: {error.reason}") from error
        if not raw:
            return None
        return json.loads(raw)

    # Projects and branches

    def projects(self) -> list[dict[str, Any]]:
        return self.request("GET", "/projects") or []

    def project(self, project: str) -> dict[str, Any] | None:
        try:
            return self.request("GET", f"/projects/{project}")
        except FlexoError as error:
            if error.status == 404:
                return None
            raise

    def create_project(
        self, project: str, name: str, branch: str, description: str = ""
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            "/projects",
            {
                "@type": "Project",
                "@id": project,
                "name": name,
                "description": description,
                "defaultBranch": {"@id": branch},
            },
        )

    def branches(self, project: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/projects/{project}/branches") or []

    def branch(self, project: str, branch: str) -> dict[str, Any] | None:
        try:
            return self.request("GET", f"/projects/{project}/branches/{branch}")
        except FlexoError as error:
            if error.status == 404:
                return None
            raise

    def create_branch(self, project: str, branch: str, head: str, name: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/projects/{project}/branches",
            {"@type": "Branch", "@id": branch, "name": name, "head": {"@id": head}},
        )

    # Commits and elements

    def commit(
        self,
        project: str,
        branch: str,
        change: list[dict[str, Any]],
        description: str = "",
        replace: bool = False,
    ) -> dict[str, Any]:
        query = {"branchId": branch}
        if replace:
            query["replace"] = "true"
        return self.request(
            "POST",
            f"/projects/{project}/commits",
            {"@type": "Commit", "description": description, "change": change},
            query,
        )

    def commits(self, project: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/projects/{project}/commits") or []

    def elements(self, project: str, commit: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/projects/{project}/commits/{commit}/elements") or []

    def element(self, project: str, commit: str, element: str) -> dict[str, Any]:
        return self.request("GET", f"/projects/{project}/commits/{commit}/elements/{element}")

    def roots(self, project: str, commit: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/projects/{project}/commits/{commit}/roots") or []


def sparql(endpoint: str, query: str, timeout: float = 600.0) -> list[dict[str, Any]]:
    """Run a SELECT query against a SPARQL endpoint and return its bindings."""
    data = urllib.parse.urlencode({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        method="POST",
        headers={
            "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise FlexoError(
            f"SPARQL at {endpoint}: HTTP {error.code}", error.code, error.read().decode()
        ) from error
    return result["results"]["bindings"]
