"""The mirror: one git commit of a Weft project becomes one commit on a Flexo branch.

The mirror is one way (Weft decisions 0001 and 0015). It reads git and writes Flexo,
and never reads Flexo back into git.

A commit is sent as the change from the state the Flexo branch's head holds: the
elements added or changed, and a ``null`` payload for each element removed. The first
commit on a branch, or any commit whose branch head is not the state the local record
describes, is sent whole with ``replace=true``, which replaces the branch's content. A
git commit that changes no element is recorded against the branch's current head and
makes no Flexo commit (Flexo refuses an empty commit).
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flexo_weft import convert as conv
from flexo_weft import sources as src
from flexo_weft.client import Client, FlexoError
from flexo_weft.record import Record, flexo_id


class MirrorError(Exception):
    """The mirror cannot do what it was asked."""


def git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise MirrorError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


@dataclass
class Settings:
    """What one mirror run works on."""

    root: Path
    """The Weft project's root, the directory of its ``weft.toml``."""
    configuration: Path
    """The project's ``weft.toml``."""
    url: str
    """The SysML v2 API base URL."""
    project: str
    """The Flexo project id."""
    name: str
    """The Flexo project name."""
    library: Path
    """The SysML standard library directory (``sysml.library``)."""
    form: str = "full"
    """``full`` or ``compact`` JSON (:data:`flexo_weft.convert.FORMATS`)."""
    untracked: tuple[str, ...] = ()
    """Patterns of gitignored sources read from the working tree (``generated/*.sysml``)."""
    sources: tuple[str, ...] | None = None
    """Source patterns in place of the ``[model]`` table's (Weft's ``--sources``)."""
    profile: bool | None = None
    """Whether the profile is added, in place of the ``[model]`` table's (Weft's ``--profile``)."""
    token: str | None = None
    live_branch: str = "live"
    record_dir: Path | None = None
    log: Callable[[str], None] = field(default=lambda message: print(message, file=sys.stderr))

    @property
    def client(self) -> Client:
        return Client(self.url, self.token)

    def sources_at(self, commit: str) -> src.Sources:
        return src.sources_at(
            self.root, self.configuration, commit, self.untracked, self.sources, self.profile
        )

    def working_tree(self) -> src.Sources:
        return src.working_tree_sources(
            self.root, self.configuration, self.untracked, self.sources, self.profile
        )

    def record(self) -> Record:
        directory = self.record_dir or Path(
            git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        ) / "flexo-weft"
        return Record.load(directory, self.url, self.project)


def default_branch_name(root: Path) -> str:
    """The checked-out git branch, else ``main``."""
    name = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    return name or "main"


def resolve(root: Path, ref: str) -> str:
    return git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")


def branch_of(root: Path, ref: str | None) -> str:
    """The Flexo branch a ref mirrors to: the ref's branch name, else the checked-out branch."""
    if ref:
        full = git(root, "rev-parse", "--symbolic-full-name", ref, check=False)
        if full.startswith("refs/heads/"):
            return flexo_id(full[len("refs/heads/"):])
        if full.startswith("refs/remotes/"):
            return flexo_id(full.split("/", 3)[3])
    return flexo_id(default_branch_name(root))


def init(settings: Settings, branch: str | None = None) -> dict[str, Any]:
    """Create the Flexo project and its default branch, if they do not exist."""
    client = settings.client
    branch = branch or flexo_id(default_branch_name(settings.root))
    project = client.project(settings.project)
    if project is None:
        description = f"One-way mirror of the Weft project {settings.configuration} (flexo-weft)"
        project = client.create_project(settings.project, settings.name, branch, description)
        settings.log(f"created project {settings.project} with branch {branch}")
    else:
        settings.log(f"project {settings.project} exists")
    if client.branch(settings.project, branch) is None:
        ensure_branch(settings, branch)
    return project


def ensure_branch(settings: Settings, branch: str, start: str | None = None) -> dict[str, Any]:
    """Return the Flexo branch, creating it at ``start`` (a Flexo commit) when it is missing.

    Without ``start``, a new branch starts at the head of the project's default branch.
    """
    client = settings.client
    found = client.branch(settings.project, branch)
    if found is not None:
        return found
    project = client.project(settings.project)
    if project is None:
        raise MirrorError(f"no project {settings.project} on {settings.url}; run flexo-weft init")
    if start is None:
        default = project["defaultBranch"]["@id"]
        head = client.branch(settings.project, default)
        if head is None or not head.get("head"):
            raise MirrorError(f"the default branch {default} has no head to start {branch} at")
        start = head["head"]["@id"]
    settings.log(f"creating branch {branch} at {start}")
    return client.create_branch(settings.project, branch, start, branch)


def _settings_tag(settings: Settings) -> str:
    """A digest of the settings a conversion depends on, recorded with each commit."""
    text = f"{settings.form}|{','.join(settings.untracked)}|{settings.sources}|{settings.profile}"
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def holds(settings: Settings, flexo_commit: str, elements: list[dict[str, Any]]) -> bool:
    """Whether the Flexo commit holds exactly ``elements`` (compared after read-back)."""
    try:
        remote = settings.client.elements(settings.project, flexo_commit)
    except FlexoError:
        return False
    if len(remote) != len(elements):
        return False
    local = {e["@id"]: conv.digest(conv.normalized(e)) for e in elements}
    return local == {e.get("@id"): conv.digest(conv.normalized(e)) for e in remote}


def commit_state(
    settings: Settings,
    branch: str,
    elements: list[dict[str, Any]],
    description: str,
) -> tuple[str | None, conv.Delta | None, bool, float]:
    """Commit ``elements`` as the new state of ``branch``.

    Returns:
        The Flexo commit id (``None`` when nothing changed), the delta sent (``None``
        when the state was sent whole), whether the state was sent whole, and the seconds
        the Flexo request took.
    """
    client = settings.client
    record = settings.record()
    found = client.branch(settings.project, branch)
    head = found["head"]["@id"] if found and found.get("head") else None
    cached = record.load_digests(branch)
    new_digests = conv.digests(elements)
    whole = cached is None or cached.get("flexo") != head
    if whole and head and holds(settings, head, elements):
        # A whole commit whose answer was lost (the request timed out after layer 1 had
        # accepted it), or a branch someone else already brought to this state: adopt
        # the head rather than load the model again.
        settings.log(f"{branch} head {head} already holds these {len(elements)} elements; adopting it")
        record.save_digests(branch, head, new_digests, form=settings.form)
        settings.adopted = True
        return head, None, True, 0.0
    started = time.monotonic()
    if whole:
        change = [{"@type": "DataVersion", "identity": {"@id": e["@id"]}, "payload": e} for e in elements]
        result = client.commit(settings.project, branch, change, description, replace=True)
        delta = None
    else:
        delta = conv.delta(cached["digests"], elements)
        if delta.empty:
            return None, delta, False, 0.0
        result = client.commit(settings.project, branch, conv.changes(delta), description)
    seconds = time.monotonic() - started
    flexo_commit = result["@id"]
    record.save_digests(branch, flexo_commit, new_digests, form=settings.form)
    return flexo_commit, delta, whole, seconds


def push(settings: Settings, ref: str = "HEAD", branch: str | None = None, force: bool = False) -> dict[str, Any]:
    """Mirror the commit ``ref`` names to ``branch`` (default: the ref's git branch).

    A commit already mirrored to the branch is skipped. A commit that does not descend
    from the branch's last mirrored commit is refused unless ``force``.
    """
    root = settings.root
    commit = resolve(root, ref)
    if not commit:
        raise MirrorError(f"{ref} names no commit in {root}")
    branch = branch or branch_of(root, ref if ref != "HEAD" else None)
    record = settings.record()
    entry = record.mirrored(branch, commit)
    if entry is not None:
        settings.log(f"{commit[:12]} is already mirrored to {branch} as {entry['flexo']}")
        return {**entry, "skipped": True}
    last = record.head(branch)
    if last and not force:
        ancestor = subprocess.run(
            ["git", "-C", str(root), "merge-base", "--is-ancestor", last["git"], commit]
        ).returncode == 0
        if not ancestor:
            raise MirrorError(
                f"{commit[:12]} does not descend from {last['git'][:12]}, the last commit "
                f"mirrored to {branch}; use --force to mirror it anyway"
            )
    ensure_branch(settings, branch)
    subject = git(root, "log", "-1", "--format=%s", commit)
    started = time.monotonic()
    sources = settings.sources_at(commit)
    elements = conv.convert(sources, settings.library, settings.form)
    converted = time.monotonic() - started
    description = f"git {commit} {subject}"
    flexo_commit, delta, whole, seconds = commit_state(settings, branch, elements, description)
    record = settings.record()
    entry = {
        "git": commit,
        "flexo": flexo_commit or (record.head(branch) or {}).get("flexo"),
        "unchanged": flexo_commit is None,
        "elements": len(elements),
        "sent": len(elements) if whole else (len(delta.upserts) + len(delta.deletes) if delta else 0),
        "whole": whole,
        "adopted": settings.__dict__.pop("adopted", False),
        "untracked": list(sources.untracked),
        "settings": _settings_tag(settings),
        "convert_seconds": round(converted, 2),
        "flexo_seconds": round(seconds, 2),
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if flexo_commit is None and entry["flexo"] is None:
        entry["flexo"] = record.load_digests(branch)["flexo"]
    record.add(branch, entry)
    if flexo_commit is None:
        settings.log(f"{commit[:12]} changes no element; recorded against {entry['flexo']}")
    else:
        how = "whole" if whole else f"{len(delta.upserts)} upserts, {len(delta.deletes)} deletes"
        settings.log(
            f"{commit[:12]} -> {branch} {flexo_commit} ({len(elements)} elements, {how}; "
            f"convert {converted:.1f}s, Flexo {seconds:.1f}s)"
        )
    return entry


def touches(root: Path, parent: str, commit: str) -> bool:
    """Whether ``commit`` changes any file under the project root since ``parent``."""
    return subprocess.run(
        ["git", "-C", str(root), "diff", "--quiet", parent, commit, "--", "."]
    ).returncode != 0


def sync(
    settings: Settings,
    ref: str | None = None,
    branch: str | None = None,
    since: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Mirror each first-parent commit of ``ref``'s branch not yet mirrored, oldest first.

    ``since`` starts the history at that commit (included), for a project whose early
    history need not be mirrored. A commit that changes no file under the project root
    is recorded against the previous commit's Flexo commit without converting.
    """
    root = settings.root
    ref = ref or default_branch_name(root)
    branch = branch or branch_of(root, ref)
    head = resolve(root, ref)
    if not head:
        raise MirrorError(f"{ref} names no commit")
    args = ["rev-list", "--first-parent", "--reverse", head]
    if since:
        start = resolve(root, since)
        parents = git(root, "rev-list", "--parents", "-n", "1", start).split()[1:]
        args = ["rev-list", "--first-parent", "--reverse", f"{parents[0]}..{head}"] if parents else args
    commits = [c for c in git(root, *args).split() if c]
    record = settings.record()
    todo = [c for c in commits if record.mirrored(branch, c) is None]
    if limit is not None:
        todo = todo[:limit]
    settings.log(f"{len(todo)} of {len(commits)} commits of {ref} to mirror to {branch}")
    done: list[dict[str, Any]] = []
    for commit in todo:
        record = settings.record()
        last = record.head(branch)
        parent = git(root, "rev-parse", f"{commit}^", check=False)
        if last and parent and last["git"] == parent and not touches(root, parent, commit):
            entry = {
                "git": commit,
                "flexo": last["flexo"],
                "unchanged": True,
                "elements": last.get("elements"),
                "sent": 0,
                "whole": False,
                "untracked": last.get("untracked", []),
                "settings": _settings_tag(settings),
                "convert_seconds": 0,
                "flexo_seconds": 0,
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            record.add(branch, entry)
            settings.log(f"{commit[:12]} changes nothing under the project; recorded against {last['flexo']}")
            done.append(entry)
            continue
        done.append(push(settings, commit, branch))
    return done


def fingerprint(root: Path, patterns: tuple[str, ...]) -> tuple:
    """The modification time and size of every file under ``root`` the patterns match, and of the index."""
    stamp: list[tuple] = []
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            if path.is_file():
                st = path.stat()
                stamp.append((str(path), st.st_mtime_ns, st.st_size))
    index = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    if index.exists():
        st = index.stat()
        stamp.append(("index", st.st_mtime_ns, st.st_size))
    return tuple(stamp)


def mirror_working_tree(settings: Settings, branch: str, start: str | None = None) -> dict[str, Any]:
    """Commit the working tree's model to ``branch`` (created at ``start`` when missing)."""
    record = settings.record()
    if settings.client.branch(settings.project, branch) is None:
        source = start or branch_of(settings.root, None)
        base = settings.client.branch(settings.project, source)
        head = base["head"]["@id"] if base and base.get("head") else None
        ensure_branch(settings, branch, head)
        cached = record.load_digests(source)
        if cached is not None and cached.get("flexo") == head:
            record.save_digests(branch, head, cached["digests"], form=cached.get("form"))
    started = time.monotonic()
    sources = settings.working_tree()
    elements = conv.convert(sources, settings.library, settings.form)
    converted = time.monotonic() - started
    head_commit = git(settings.root, "rev-parse", "HEAD", check=False)
    description = f"working tree at {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} on git {head_commit}"
    flexo_commit, delta, whole, seconds = commit_state(settings, branch, elements, description)
    entry = {
        "git": f"working-tree:{head_commit}",
        "flexo": flexo_commit,
        "unchanged": flexo_commit is None,
        "elements": len(elements),
        "whole": whole,
        "convert_seconds": round(converted, 2),
        "flexo_seconds": round(seconds, 2),
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if flexo_commit is None:
        settings.log("the working tree changes no element")
    else:
        record = settings.record()
        branch_record = record.branch(branch)
        branch_record["commits"] = (branch_record["commits"] + [entry])[-50:]
        record.save()
        how = "whole" if whole else f"{len(delta.upserts)} upserts, {len(delta.deletes)} deletes"
        settings.log(
            f"working tree -> {branch} {flexo_commit} ({len(elements)} elements, {how}; "
            f"convert {converted:.1f}s, Flexo {seconds:.1f}s)"
        )
    return entry


def watch(
    settings: Settings,
    branch: str | None = None,
    interval: float = 2.0,
    once: bool = False,
    start: str | None = None,
) -> None:
    """Mirror the working tree to ``branch`` (default ``live``) each time a source changes.

    The working tree is read as Weft reads it (tracked files, plus the ``untracked``
    patterns through a scratch index). A conversion error is reported and the watch
    goes on.
    """
    branch = branch or settings.live_branch
    configuration_patterns = ("*.sysml", "*.kerml", "**/*.sysml", "**/*.kerml", "weft.toml")
    patterns = tuple(dict.fromkeys(configuration_patterns + settings.untracked))
    last: tuple | None = None
    while True:
        stamp = fingerprint(settings.root, patterns)
        if stamp != last:
            last = stamp
            try:
                mirror_working_tree(settings, branch, start)
            except (src.SourceError, conv.ConversionError) as error:
                settings.log(f"not mirrored: {error}")
        if once:
            return
        time.sleep(interval)
