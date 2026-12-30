"""The ``flexo-weft`` command.

Settings come from, in order of precedence: the command line, the environment
(``FLEXO_WEFT_URL``, ``FLEXO_WEFT_TOKEN``), the ``[flexo]`` table of a
``flexo-weft.toml`` beside the project's ``weft.toml``, and the defaults.

```toml
# flexo-weft.toml
[flexo]
url = "http://127.0.0.1:9083"     # the SysML v2 API (flexo-sysmlv2)
project = "sewol-models"          # default: the path of [project] base in weft.toml
name = "Sewol mission engineering model"
json = "full"                     # or "compact"
untracked = ["generated/*.sysml"] # gitignored sources read from the working tree
live-branch = "live"              # the branch `watch` writes
token-file = "~/.config/flexo/token"
```
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

from flexo_weft import convert as conv
from flexo_weft import mirror
from flexo_weft import sources as src
from flexo_weft.client import FlexoError
from flexo_weft.record import project_id_from_base

DEFAULT_URL = "http://127.0.0.1:9083"


def find_configuration(start: Path) -> Path:
    for directory in [start, *start.parents]:
        if (directory / "weft.toml").is_file():
            return directory / "weft.toml"
    raise SystemExit(f"flexo-weft: no weft.toml in {start} or above; use --project-dir")


def library_path(option: str | None) -> Path:
    if option:
        return Path(option).expanduser()
    if os.environ.get("WEFT_SYSML_LIBRARY"):
        return Path(os.environ["WEFT_SYSML_LIBRARY"])
    try:
        from weft import standard_library

        return standard_library.resolve()
    except Exception as error:
        raise SystemExit(
            f"flexo-weft: no SysML standard library ({error}); give --library, set "
            "WEFT_SYSML_LIBRARY, or run `weft library install`"
        ) from error


def settings_from(args: argparse.Namespace) -> mirror.Settings:
    start = Path(args.project_dir).resolve() if args.project_dir else Path.cwd()
    configuration = find_configuration(start)
    root = Path(args.root).resolve() if args.root else configuration.parent
    weft = tomllib.loads(configuration.read_text(encoding="utf-8-sig"))
    own_file = Path(args.config) if args.config else configuration.parent / "flexo-weft.toml"
    own: dict[str, Any] = {}
    if own_file.is_file():
        own = tomllib.loads(own_file.read_text()).get("flexo", {})
    base = weft.get("project", {}).get("base", "")
    project = args.flexo_project or own.get("project") or project_id_from_base(base or root.name)
    token = args.token or os.environ.get("FLEXO_WEFT_TOKEN")
    token_file = args.token_file or own.get("token-file")
    if not token and token_file:
        token = Path(token_file).expanduser().read_text().strip()
    untracked = tuple(args.untracked) if args.untracked is not None else tuple(own.get("untracked", ()))
    return mirror.Settings(
        root=root,
        configuration=configuration,
        url=args.url or os.environ.get("FLEXO_WEFT_URL") or own.get("url") or DEFAULT_URL,
        project=project,
        name=own.get("name") or project,
        library=library_path(args.library or own.get("library")),
        form=args.json or own.get("json", "full"),
        untracked=untracked,
        sources=tuple(args.sources) if args.sources else (tuple(own["sources"]) if own.get("sources") else None),
        profile=args.profile if args.profile is not None else own.get("profile"),
        token=token,
        live_branch=own.get("live-branch", "live"),
        record_dir=Path(args.record_dir) if args.record_dir else None,
    )


def cmd_init(args: argparse.Namespace) -> int:
    settings = settings_from(args)
    project = mirror.init(settings, args.branch)
    print(json.dumps(project, indent=2))
    return 0


def cmd_push(args: argparse.Namespace) -> int:
    settings = settings_from(args)
    entry = mirror.push(settings, args.ref, args.branch, args.force)
    print(json.dumps(entry, indent=2))
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    settings = settings_from(args)
    started = time.monotonic()
    done = mirror.sync(settings, args.ref, args.branch, args.since, args.limit)
    made = [e for e in done if not e.get("unchanged")]
    print(
        json.dumps(
            {"mirrored": len(done), "flexo_commits": len(made), "seconds": round(time.monotonic() - started, 1)},
            indent=2,
        )
    )
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    settings = settings_from(args)
    try:
        mirror.watch(settings, args.branch, args.interval, args.once, args.start)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    settings = settings_from(args)
    record = settings.record()
    out: dict[str, Any] = {
        "project_root": str(settings.root),
        "server": settings.url,
        "project": settings.project,
        "json": settings.form,
        "untracked": list(settings.untracked),
        "record": str(record.path),
    }
    try:
        client = settings.client
        out["flexo_project"] = client.project(settings.project)
        out["flexo_branches"] = (
            {b["@id"]: b.get("head", {}).get("@id") for b in client.branches(settings.project)}
            if out["flexo_project"]
            else {}
        )
    except FlexoError as error:
        out["flexo_error"] = str(error)
    branches: dict[str, Any] = {}
    for name, data in record.branches.items():
        commits = data.get("commits", [])
        head = commits[-1] if commits else None
        branches[name] = {
            "mirrored": len(commits),
            "flexo_commits": len({c["flexo"] for c in commits if not c.get("unchanged")}),
            "last_git": head and head["git"],
            "last_flexo": head and head["flexo"],
            "in_step": bool(head) and out.get("flexo_branches", {}).get(name) == head["flexo"],
        }
    out["branches"] = branches
    branch = mirror.branch_of(settings.root, None)
    ref = mirror.default_branch_name(settings.root)
    commits = mirror.git(settings.root, "rev-list", "--first-parent", ref, check=False).split()
    out["unmirrored_on_" + branch] = sum(1 for c in commits if record.mirrored(branch, c) is None)
    print(json.dumps(out, indent=2))
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    """Write the JSON a push would send, without Flexo (for inspection and tests)."""
    settings = settings_from(args)
    if args.working_tree:
        sources = settings.working_tree()
    else:
        sources = settings.sources_at(mirror.resolve(settings.root, args.ref))
    elements = conv.convert(sources, settings.library, settings.form)
    out = sys.stdout if args.output == "-" else open(args.output, "w")
    json.dump(elements, out)
    if out is not sys.stdout:
        out.close()
    print(
        f"{len(elements)} elements from {len(sources.project)} sources "
        f"({len(sources.untracked)} untracked) + {len(sources.packaged)} packaged",
        file=sys.stderr,
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Read a mirrored commit back through the API and SPARQL and compare it with Weft's view."""
    from flexo_weft import verify

    settings = settings_from(args)
    commit = mirror.resolve(settings.root, args.ref)
    branch = args.branch or mirror.branch_of(settings.root, args.ref if args.ref != "HEAD" else None)
    entry = settings.record().mirrored(branch, commit)
    if entry is None:
        raise mirror.MirrorError(f"{commit[:12]} is not mirrored to {branch}; run flexo-weft push first")
    sources = settings.sources_at(commit)
    local = conv.convert(sources, settings.library, settings.form)
    out: dict[str, Any] = {"git": commit, "branch": branch, "flexo_commit": entry["flexo"]}
    started = time.monotonic()
    remote = settings.client.elements(settings.project, entry["flexo"])
    out["api_read_seconds"] = round(time.monotonic() - started, 1)
    out["api"] = verify.compare_api(local, remote, args.sample)
    del remote
    if args.layer1:
        endpoint = (
            f"{args.layer1.rstrip('/')}/orgs/{args.org}/repos/{settings.project}"
            f"/locks/Commit.{entry['flexo']}/query"
        )
        token = settings.token
        if not token and args.layer1_token_file:
            token = Path(args.layer1_token_file).read_text().strip()
        started = time.monotonic()
        out["sparql"] = verify.sparql_checks(endpoint, token, local)
        out["sparql_seconds"] = round(time.monotonic() - started, 1)
    out["weft"] = verify.weft_iris(settings.configuration, local, bool(sources.packaged))
    print(json.dumps(out, indent=2, default=str))
    return 0


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project-dir", "-C", help="the Weft project (its weft.toml); default: search up from here")
    common.add_argument("--config", help="flexo-weft.toml (default: beside weft.toml)")
    common.add_argument("--url", help=f"SysML v2 API base URL (default {DEFAULT_URL})")
    common.add_argument("--flexo-project", help="Flexo project id")
    common.add_argument("--token", help="bearer token (or FLEXO_WEFT_TOKEN)")
    common.add_argument("--token-file", help="file holding the bearer token")
    common.add_argument("--library", help="SysML standard library directory (sysml.library)")
    common.add_argument("--json", choices=conv.FORMATS, help="full (default) or compact JSON")
    common.add_argument(
        "--untracked",
        action="append",
        help="pattern of gitignored sources to read from the working tree (repeatable)",
    )
    common.add_argument("--root", help="the project root, when it is not the directory of weft.toml (Weft's --root)")
    common.add_argument("--sources", action="append", help="source pattern relative to the root, in place of [model] sources (repeatable)")
    common.add_argument("--profile", action=argparse.BooleanOptionalAction, default=None, help="add Weft's profile (in place of [model] profile)")
    common.add_argument("--record-dir", help="where the git-to-Flexo record is kept (default: in the git directory)")

    top = argparse.ArgumentParser(prog="flexo-weft", description="One-way mirror of a Weft project into Flexo MMS")
    sub = top.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", parents=[common], help="create the Flexo project and branch")
    p.add_argument("--branch", help="the default branch (default: the checked-out git branch)")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("push", parents=[common], help="mirror one commit")
    p.add_argument("ref", nargs="?", default="HEAD")
    p.add_argument("--branch", help="Flexo branch (default: the ref's git branch)")
    p.add_argument("--force", action="store_true", help="mirror a commit that does not descend from the last one")
    p.set_defaults(func=cmd_push)

    p = sub.add_parser("sync", parents=[common], help="mirror every commit of a branch not yet mirrored")
    p.add_argument("ref", nargs="?", help="git branch (default: the checked-out one)")
    p.add_argument("--branch", help="Flexo branch (default: the git branch's name)")
    p.add_argument("--since", help="start at this commit (included)")
    p.add_argument("--limit", type=int, help="mirror at most this many commits")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("watch", parents=[common], help="mirror the working tree on change")
    p.add_argument("--branch", help="Flexo branch (default: live)")
    p.add_argument("--start", help="Flexo branch to start a new live branch from (default: the git branch's)")
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--once", action="store_true", help="mirror once and exit")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("status", parents=[common], help="what is mirrored where")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("verify", parents=[common], help="read a mirrored commit back and compare")
    p.add_argument("ref", nargs="?", default="HEAD")
    p.add_argument("--branch")
    p.add_argument("--sample", type=int, default=500, help="elements to compare key by key")
    p.add_argument("--layer1", help="layer 1 base URL, for SPARQL (for example http://127.0.0.1:9080)")
    p.add_argument("--org", default="sysmlv2")
    p.add_argument("--layer1-token-file", help="token for layer 1 (the local stack's is state/token)")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("convert", parents=[common], help="write the JSON a push would send")
    p.add_argument("ref", nargs="?", default="HEAD")
    p.add_argument("--working-tree", action="store_true")
    p.add_argument("--output", "-o", default="-")
    p.set_defaults(func=cmd_convert)
    return top


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except (mirror.MirrorError, src.SourceError, conv.ConversionError, FlexoError) as error:
        print(f"flexo-weft: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
