"""The sources of a Weft project at a git commit or in the working tree, named as Weft names them.

Weft passes the toolkit each file's path relative to the project root, with ``/``
separators, read as UTF-8 without a byte order mark and with LF line ends (Weft SPEC
R2.4). An element's identifier depends on that name (Weft OQ2), so the mirror reads the
sources through Weft's own functions (``weft.refs.sources_at`` at a commit,
``weft.versions.working_tree_sources`` for the working tree) and adds the packaged
profile when the project's ``[model]`` table asks for it. This module is the only one
that imports Weft; if Weft states an interface for the conversion (Weft decision 0015,
open point 2), only this module changes.

The model's gitignored generated sources (``generated/*.sysml`` in sewol-proto, which
its ``tools/weft.sh`` adds to a scratch git index) are not in any commit. ``untracked``
patterns name such files; they are read from the working tree and named like the
others, and the result records that it holds them, because a commit's mirror then
depends on the working tree.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path


class SourceError(Exception):
    """The project's sources cannot be read."""


@dataclass(frozen=True)
class Sources:
    """The ``(source name, text)`` pairs one conversion reads."""

    project: tuple[tuple[str, str], ...]
    """The project's sources, each named by its path relative to the project root."""
    packaged: tuple[tuple[str, str], ...] = ()
    """Library packages the Weft package ships (the profile), under their fixed names."""
    untracked: tuple[str, ...] = field(default=())
    """The names among ``project`` read from the working tree although git does not track them."""

    def all(self) -> list[tuple[str, str]]:
        """Every source, in name order, as the toolkit's ``Session.from_sources`` takes them."""
        return sorted([*self.project, *self.packaged])


def normalize_text(data: bytes, name: str) -> str:
    """Return a file's text as Weft reads it: UTF-8, no byte order mark, LF line ends."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SourceError(f"{name} is not UTF-8") from error
    return text.replace("\r\n", "\n").replace("\r", "\n")


def source_name(root: Path, path: Path) -> str:
    """Return the R2.4 source name of ``path``: relative to ``root``, ``/``-separated."""
    relative = path.resolve().relative_to(root.resolve())
    return relative.as_posix()


def matches(name: str, pattern: str) -> bool:
    """Whether a source name matches a ``/``-separated pattern; ``*`` does not cross ``/``."""
    if name.count("/") != pattern.count("/"):
        return False
    return all(fnmatch.fnmatchcase(a, b) for a, b in zip(name.split("/"), pattern.split("/")))


def git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Run git in ``root`` and return its standard output."""
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, env=env
    )
    if result.returncode != 0:
        raise SourceError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def tracked_names(root: Path, commit: str | None) -> set[str]:
    """The names of the files under ``root`` that ``commit``'s tree (or the index) holds."""
    if commit is None:
        out = git(root, "ls-files", "-z", "--", ".")
    else:
        out = git(root, "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit)
        prefix = git(root, "rev-parse", "--show-prefix").strip()
        return {p[len(prefix):] for p in out.split("\0") if p and p.startswith(prefix)}
    return {p for p in out.split("\0") if p}


def untracked_sources(
    root: Path, patterns: Sequence[str], tracked: set[str]
) -> list[tuple[str, str]]:
    """The working tree's files under ``root`` that ``patterns`` match and ``tracked`` lacks."""
    found: list[tuple[str, str]] = []
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            if not path.is_file():
                continue
            name = source_name(root, path)
            if name in tracked or not matches(name, pattern):
                continue
            found.append((name, normalize_text(path.read_bytes(), name)))
    return sorted(set(found))


def _weft():
    try:
        from weft import profile, refs, settings, versions
        from weft.configuration import read_configuration
        from weft.settings import Selection
    except ImportError as error:  # pragma: no cover - environment problem
        raise SourceError(
            "Weft (mdd-weft) is not importable; install it with the patched toolkit bindings"
        ) from error
    return profile, refs, settings, versions, read_configuration, Selection


def _model_settings_at(
    root: Path,
    configuration_file: Path,
    commit: str | None,
    patterns: Sequence[str] | None = None,
    with_profile: bool | None = None,
):
    """The ``[model]`` settings, each replaced by the one given (Weft's ``--sources``, ``--profile``)."""
    profile, refs, settings, versions, read_configuration, Selection = _weft()
    stated = read_configuration(configuration_file)
    selection = Selection(tuple(patterns) if patterns else None, with_profile)
    if commit is None:
        return selection.over(stated.model, str(configuration_file))
    try:
        return versions.model_at(root, commit, selection, stated, configuration_file)
    except TypeError:  # pragma: no cover - older Weft
        return selection.over(stated.model, str(configuration_file))


def sources_at(
    root: Path,
    configuration_file: Path,
    commit: str,
    untracked: Sequence[str] = (),
    patterns: Sequence[str] | None = None,
    with_profile: bool | None = None,
) -> Sources:
    """Return the project's sources at ``commit``, as Weft derives the commit.

    The ``[model]`` table of the ``weft.toml`` at ``commit`` (else the working tree's)
    gives the source patterns and whether the profile is added.
    """
    profile, refs, *_ = _weft()
    model = _model_settings_at(root, configuration_file, commit, patterns, with_profile)
    try:
        project = refs.sources_at(root, commit, list(model.sources))
    except Exception as error:
        raise SourceError(str(error)) from error
    extra = untracked_sources(root, untracked, tracked_names(root, commit)) if untracked else []
    names = {name for name, _ in project}
    extra = [(n, t) for n, t in extra if n not in names]
    packaged = (profile.source(),) if model.profile else ()
    return Sources(tuple(sorted([*project, *extra])), packaged, tuple(n for n, _ in extra))


@contextmanager
def scratch_index(root: Path, untracked: Sequence[str]) -> Iterator[None]:
    """Set ``GIT_INDEX_FILE`` to a copy of the index with the ``untracked`` files added.

    This is what sewol-proto's ``tools/weft.sh`` and the workbench do, so that Weft's
    working-tree reader, which reads only tracked files, sees the generated sources.
    """
    if not untracked:
        yield
        return
    env = {k: v for k, v in os.environ.items() if k != "GIT_INDEX_FILE"}
    real = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index", env=env).strip())
    with tempfile.TemporaryDirectory(prefix="flexo-weft-index-") as tmp:
        index = Path(tmp) / "index"
        shutil.copyfile(real, index)
        env["GIT_INDEX_FILE"] = str(index)
        paths = [p for pattern in untracked for p in sorted(root.glob(pattern)) if p.is_file()]
        if paths:
            git(root, "add", "-f", "--", *[source_name(root, p) for p in paths], env=env)
        previous = os.environ.get("GIT_INDEX_FILE")
        os.environ["GIT_INDEX_FILE"] = str(index)
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop("GIT_INDEX_FILE", None)
            else:
                os.environ["GIT_INDEX_FILE"] = previous


def working_tree_sources(
    root: Path,
    configuration_file: Path,
    untracked: Sequence[str] = (),
    patterns: Sequence[str] | None = None,
    with_profile: bool | None = None,
) -> Sources:
    """Return the project's sources in the working tree, as Weft reads them.

    The files git tracks (with the ``untracked`` files added through a scratch index)
    are read with the contents the working tree holds.
    """
    profile, refs, settings, versions, *_ = _weft()
    model = _model_settings_at(root, configuration_file, None, patterns, with_profile)
    tracked = tracked_names(root, None)
    with scratch_index(root, untracked):
        try:
            raw = versions.working_tree_sources(root, list(model.sources))
        except Exception as error:
            raise SourceError(str(error)) from error
    read = {name: normalize_text(data, name) for name, data in raw}
    # An untracked pattern the [model] table does not list is added as at a commit.
    for name, text in untracked_sources(root, untracked, tracked):
        read.setdefault(name, text)
    project = tuple(sorted(read.items()))
    packaged = (profile.source(),) if model.profile else ()
    extra = tuple(name for name, _ in project if name not in tracked)
    return Sources(project, packaged, extra)
