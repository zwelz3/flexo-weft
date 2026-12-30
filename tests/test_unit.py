"""Unit tests for naming, conversion, deltas and the record. No Flexo needed."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from flexo_weft import convert as conv
from flexo_weft import sources as src
from flexo_weft.record import Record, flexo_id, project_id_from_base

MODEL = """package Demo {
\tpart def Pump;
\tpart def Skid {
\t\tpart pump : Pump;
\t}
}
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def make_repo(tmp: Path, subdir: str = "model", crlf: bool = False) -> Path:
    """A git repository holding one Weft project under ``subdir``."""
    tmp.mkdir(parents=True, exist_ok=True)
    git(tmp, "init", "-q", "-b", "main")
    git(tmp, "config", "user.email", "t@example.org")
    git(tmp, "config", "user.name", "t")
    root = tmp / subdir
    (root / "parts").mkdir(parents=True)
    (root / "weft.toml").write_text(
        '[project]\nbase = "https://example.org/demo/models/"\n\n[model]\nsources = ["*.sysml", "parts/*.sysml"]\nprofile = false\n'
    )
    text = MODEL.replace("\n", "\r\n") if crlf else MODEL
    (root / "demo.sysml").write_bytes(("\ufeff" if crlf else "").encode() + text.encode())
    (root / "parts" / "valve.sysml").write_text("package Valves { part def Valve; }\n")
    (tmp / ".gitignore").write_text(f"{subdir}/generated/\n")
    git(tmp, "add", "-A")
    git(tmp, "commit", "-qm", "first")
    return root


# Naming (Weft SPEC R2.4)


def test_normalize_text_drops_bom_and_folds_line_ends():
    assert src.normalize_text(b"\xef\xbb\xbfa\r\nb\rc\n", "x") == "a\nb\nc\n"


def test_normalize_text_refuses_non_utf8():
    with pytest.raises(src.SourceError):
        src.normalize_text(b"\xff\xfe", "x.sysml")


def test_source_name_is_relative_with_slashes(tmp_path: Path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    path = tmp_path / "a" / "b" / "c.sysml"
    path.write_text("")
    assert src.source_name(tmp_path, path) == "a/b/c.sysml"


@pytest.mark.parametrize(
    ("name", "pattern", "expected"),
    [
        ("x.sysml", "*.sysml", True),
        ("generated/x.sysml", "*.sysml", False),
        ("generated/x.sysml", "generated/*.sysml", True),
        ("vendor/WeftProfile.sysml", "generated/*.sysml", False),
    ],
)
def test_matches_does_not_cross_slash(name: str, pattern: str, expected: bool):
    assert src.matches(name, pattern) is expected


def test_sources_at_names_files_relative_to_the_project_root(tmp_path: Path):
    root = make_repo(tmp_path / "repo", crlf=True)
    commit = git(root, "rev-parse", "HEAD")
    sources = src.sources_at(root, root / "weft.toml", commit)
    names = [name for name, _ in sources.project]
    assert names == ["demo.sysml", "parts/valve.sysml"]
    text = dict(sources.project)["demo.sysml"]
    assert "\r" not in text and not text.startswith("\ufeff")
    assert sources.packaged == ()


def test_untracked_sources_are_added_from_the_working_tree(tmp_path: Path):
    root = make_repo(tmp_path / "repo")
    (root / "generated").mkdir()
    (root / "generated" / "data.sysml").write_text("package Data { part def Record; }\n")
    commit = git(root, "rev-parse", "HEAD")
    sources = src.sources_at(root, root / "weft.toml", commit, ["generated/*.sysml"])
    assert sources.untracked == ("generated/data.sysml",)
    assert "generated/data.sysml" in dict(sources.project)
    tree = src.working_tree_sources(root, root / "weft.toml", ["generated/*.sysml"])
    assert "generated/data.sysml" in dict(tree.project)
    assert tree.untracked == ("generated/data.sysml",)


def test_working_tree_reader_without_untracked_ignores_generated(tmp_path: Path):
    root = make_repo(tmp_path / "repo")
    (root / "generated").mkdir()
    (root / "generated" / "data.sysml").write_text("package Data;\n")
    tree = src.working_tree_sources(root, root / "weft.toml")
    assert "generated/data.sysml" not in dict(tree.project)


# Conversion


@pytest.fixture(scope="module")
def library() -> Path:
    import os

    found = os.environ.get("WEFT_SYSML_LIBRARY")
    if found:
        return Path(found)
    try:
        from weft import standard_library

        return standard_library.resolve()
    except Exception:
        pytest.skip("no SysML standard library")


def test_identifiers_do_not_depend_on_the_checkout_location(tmp_path: Path, library: Path):
    first = make_repo(tmp_path / "one")
    second = make_repo(tmp_path / "elsewhere" / "two", crlf=True)
    a = conv.convert(src.sources_at(first, first / "weft.toml", "HEAD"), library)
    b = conv.convert(src.sources_at(second, second / "weft.toml", "HEAD"), library)
    assert {e["@id"] for e in a} == {e["@id"] for e in b}
    assert len(a) > 10


def test_compact_is_a_subset_of_full_with_the_same_ids(tmp_path: Path, library: Path):
    root = make_repo(tmp_path / "repo")
    sources = src.sources_at(root, root / "weft.toml", "HEAD")
    full = conv.convert(sources, library, "full")
    compact = conv.convert(sources, library, "compact")
    assert {e["@id"] for e in compact} <= {e["@id"] for e in full}


def test_unknown_form_is_refused():
    with pytest.raises(conv.ConversionError):
        conv.convert(src.Sources(()), Path("."), "turtle")


# Deltas


def test_delta_finds_upserts_and_deletes():
    old = [{"@id": "a", "@type": "Package", "declaredName": "A"}, {"@id": "b", "@type": "Package"}]
    new = [{"@id": "a", "@type": "Package", "declaredName": "A2"}, {"@id": "c", "@type": "Package"}]
    d = conv.delta(conv.digests(old), new)
    assert [e["@id"] for e in d.upserts] == ["a", "c"]
    assert d.deletes == ["b"]
    change = conv.changes(d)
    assert change[-1] == {"@type": "DataVersion", "identity": {"@id": "b"}, "payload": None}
    assert change[0]["payload"]["declaredName"] == "A2"


def test_delta_of_the_same_state_is_empty():
    state = [{"@id": "a", "@type": "Package", "x": [1, 2], "y": None}]
    assert conv.delta(conv.digests(state), json.loads(json.dumps(state))).empty


def test_digest_ignores_key_order():
    assert conv.digest({"a": 1, "b": 2}) == conv.digest({"b": 2, "a": 1})


def test_compare_treats_integers_and_decimals_alike():
    assert conv.compare({"@id": "a", "n": 3}, {"@id": "a", "n": 3.0}) == []
    assert conv.compare({"@id": "a", "n": [1, 2]}, {"@id": "a", "n": [2, 1]}) == ["n"]
    assert conv.compare({"@id": "a", "x": None}, {"@id": "a"}) == ["x"]


# Identifiers and the record


@pytest.mark.parametrize(
    ("name", "expected"),
    [("main", "main"), ("feature/x y", "feature-x-y"), ("release_1.2", "release_1-2")],
)
def test_flexo_id(name: str, expected: str):
    assert flexo_id(name) == expected


def test_project_id_from_base():
    assert project_id_from_base("https://example.org/sewol/models/") == "sewol-models"
    assert project_id_from_base("https://example.org/weft/fprime-comccsds/") == "weft-fprime-comccsds"


def test_record_round_trip(tmp_path: Path):
    record = Record.load(tmp_path, "http://127.0.0.1:9083", "demo")
    record.add("main", {"git": "abc", "flexo": "f1"})
    record.save_digests("main", "f1", {"a": "1"}, form="full")
    again = Record.load(tmp_path, "http://127.0.0.1:9083", "demo")
    assert again.mirrored("main", "abc") == {"git": "abc", "flexo": "f1"}
    assert again.mirrored("main", "zzz") is None
    assert again.head("main")["flexo"] == "f1"
    assert again.load_digests("main") == {"flexo": "f1", "digests": {"a": "1"}, "form": "full"}
    assert Record.load(tmp_path, "http://other:1", "demo").head("main") is None


class _Elements:
    """A client stub whose ``elements`` returns a fixed read-back."""

    def __init__(self, remote):
        self.remote = remote

    def elements(self, project, commit):
        return self.remote


class _Settings:
    project = "p"

    def __init__(self, remote):
        self.client = _Elements(remote)


def test_holds_adopts_only_an_identical_read_back():
    from flexo_weft.mirror import holds

    local = [{"@id": "a", "@type": "Part", "n": 1}, {"@id": "b", "@type": "Part", "n": [1, 2]}]
    read_back = [{"n": [1.0, 2.0], "@type": "Part", "@id": "b"}, {"@id": "a", "@type": "Part", "n": 1.0}]
    assert holds(_Settings(read_back), "c", local)
    assert not holds(_Settings(read_back[:1]), "c", local)
    changed = [read_back[0], {"@id": "a", "@type": "Part", "n": 2}]
    assert not holds(_Settings(changed), "c", local)


def _cors_proxy():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "flexo-cors-proxy.py"
    spec = importlib.util.spec_from_file_location("flexo_cors_proxy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cors_proxy_serves_local_pages_and_refuses_other_sites():
    proxy = _cors_proxy()
    allowed = lambda origin, origins=(), any_origin=False: proxy.origin_allowed(origin, set(origins), any_origin)  # noqa: E731
    assert allowed(None)
    for origin in ("http://127.0.0.1:8766", "http://localhost:8765", "http://kotar.localhost:8765", "http://[::1]:8766"):
        assert allowed(origin), origin
    for origin in ("https://evil.example", "http://localhost.evil.example", "null", "file://"):
        assert not allowed(origin), origin
    assert allowed("https://kotar.app", ["https://kotar.app"])
    assert allowed("https://evil.example", any_origin=True)
