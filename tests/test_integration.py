"""Integration test against the local Flexo stack (scripts/flexo-up.sh). Skips when it is down."""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest

from flexo_weft import convert as conv
from flexo_weft import mirror
from flexo_weft import sources as src
from flexo_weft.client import Client, FlexoError

from test_unit import git, make_repo

URL = os.environ.get("FLEXO_WEFT_URL", "http://127.0.0.1:9083")

pytestmark = pytest.mark.integration


def stack_up() -> bool:
    try:
        Client(URL, timeout=60).projects()
        return True
    except (FlexoError, OSError):
        return False


@pytest.fixture(scope="module")
def library() -> Path:
    found = os.environ.get("WEFT_SYSML_LIBRARY")
    if found:
        return Path(found)
    from weft import standard_library

    return standard_library.resolve()


@pytest.fixture
def settings(tmp_path: Path, library: Path) -> mirror.Settings:
    if not stack_up():
        pytest.skip(f"no Flexo SysML v2 API at {URL}; run scripts/flexo-up.sh")
    root = make_repo(tmp_path / "repo")
    return mirror.Settings(
        root=root,
        configuration=root / "weft.toml",
        url=URL,
        project=f"flexo-weft-test-{uuid.uuid4().hex[:8]}",
        name="flexo-weft integration test",
        library=library,
        record_dir=tmp_path / "record",
        log=lambda message: None,
    )


def test_push_sync_and_read_back(settings: mirror.Settings):
    root = settings.root
    mirror.init(settings, "main")
    client = settings.client
    assert client.branch(settings.project, "main") is not None

    first = mirror.push(settings, "HEAD", "main")
    assert first["whole"] and not first["unchanged"]
    again = mirror.push(settings, "HEAD", "main")
    assert again.get("skipped")

    local = conv.convert(src.sources_at(root, root / "weft.toml", "HEAD"), settings.library)
    remote = client.elements(settings.project, first["flexo"])
    assert {e["@id"] for e in remote} == {e["@id"] for e in local}
    by_id = {e["@id"]: e for e in remote}
    assert all(not conv.compare(e, by_id[e["@id"]]) for e in local)

    # A change sends only the elements that differ; a commit outside the model changes none.
    demo = root / "demo.sysml"
    demo.write_text(demo.read_text().replace("part def Pump;", "part def Pump;\n\tpart def Motor;"))
    git(root, "commit", "-qam", "Add a motor")
    (root / "README.md").write_text("notes\n")
    git(root, "add", "README.md")
    git(root, "commit", "-qm", "Add notes")
    done = mirror.sync(settings, "main", "main")
    assert [d["unchanged"] for d in done] == [False, True]
    assert not done[0]["whole"]
    assert 0 < done[0]["sent"] < done[0]["elements"]

    head = client.branch(settings.project, "main")["head"]["@id"]
    assert head == done[0]["flexo"]
    names = {e.get("declaredName") for e in client.elements(settings.project, head)}
    assert "Motor" in names

    # A commit that does not descend from the last one mirrored is refused.
    git(root, "checkout", "-q", "-b", "side", "HEAD~2")
    (root / "parts" / "valve.sysml").write_text("package Valves { part def Valve; part def Stem; }\n")
    git(root, "commit", "-qam", "Side change")
    with pytest.raises(mirror.MirrorError):
        mirror.push(settings, "side", "main")
    git(root, "checkout", "-q", "main")


def test_watch_once_writes_the_working_tree_to_live(settings: mirror.Settings):
    mirror.init(settings, "main")
    mirror.push(settings, "HEAD", "main")
    (settings.root / "parts" / "valve.sysml").write_text("package Valves { part def Valve; part def Gate; }\n")
    mirror.watch(settings, "live", once=True, start="main")
    client = settings.client
    head = client.branch(settings.project, "live")["head"]["@id"]
    names = {e.get("declaredName") for e in client.elements(settings.project, head)}
    assert "Gate" in names
    main = client.branch(settings.project, "main")["head"]["@id"]
    assert "Gate" not in {e.get("declaredName") for e in client.elements(settings.project, main)}
    subprocess.run(["git", "-C", str(settings.root), "checkout", "--", "."], check=True)
