import os

import pytest

from knowin_agent.workspace import (FrozenChanged, IncludeError, create_workspace, freeze, resolve_includes, skillpack,
                            stage_library, verify)
from knowin_agent.workspace.files import read_json, set_writable
from knowin_agent.workspace.knowledge import check_library, seed_knowledge
from knowin_agent.workspace.permissions import assert_writable


def practice_ws(tmp_path, name="run", **kwargs):
    kwargs.setdefault("shared_library", "packaged")
    return create_workspace(tmp_path / name / "workspace", instruction="# task\n", phase="practice", **kwargs)


def test_layout_and_receipt(tmp_path):
    ws = practice_ws(tmp_path)
    for name in ("instruction.md", "skill", "skill/SKILL.md", "skill/skill.py", "shared", "scratch"):
        assert (ws.root / name).exists(), name
    assert not (ws.root / "skills").exists() and not (ws.root / "lessons").exists()
    text = (ws.skill / "SKILL.md").read_text()
    assert [f"## {n}. {p}" in text for n, p in enumerate(skillpack.PARTS, 1)] == [True] * 5
    assert "| # | What | Verification | Recovery |" in skillpack.parts(text)["Plan"]
    assert (ws.shared / "geometry.py").is_file() and (ws.shared / "README.md").is_file()
    receipt = read_json(tmp_path / "run" / "workspace.json")
    assert receipt["phase"] == "practice"
    assert receipt["shared_library"]["version"] == "packaged"
    assert set(receipt["shared_library"]["files"]) >= {"geometry.py", "contact.py"}
    assert not os.access(ws.shared / "geometry.py", os.W_OK)
    assert not os.access(ws.instruction, os.W_OK)
    assert ws.shared_unchanged()


def test_practice_and_test_permissions(tmp_path):
    ws = practice_ws(tmp_path)
    assert assert_writable(ws.root, "skill/skill.py", "practice") == ws.root / "skill/skill.py"
    assert_writable(ws.root, "skill/SKILL.md", "practice")
    assert_writable(ws.root, str(ws.root / "scratch" / "n.txt"), "practice")
    for rel in ("shared/geometry.py", "instruction.md", "notes.md", "skill"):
        with pytest.raises(PermissionError):
            assert_writable(ws.root, rel, "practice")
    for rel in ("skill/skill.py", "skill/SKILL.md"):
        with pytest.raises(PermissionError):
            assert_writable(ws.root, rel, "test")
    assert_writable(ws.root, "scratch/notes.md", "test")
    for rel in ("../escape.py", "/etc/passwd", "skill/../../x.py", "skill\\x.py"):
        with pytest.raises(PermissionError):
            assert_writable(ws.root, rel, "practice")


PLAN = "| 1 | grasp | pitched_pick | lifted | 9 |"


def write_skill(ws, plan=PLAN, code="def pitched_pick(arm):\n    return arm\n"):
    ws.write_text("skill/skill.py", code)
    ws.write_text("skill/SKILL.md", skillpack.compose({"name": "t"}, "T", {"Plan": plan}))


def test_freeze_seed_test_and_verify(tmp_path):
    ws = practice_ws(tmp_path)
    write_skill(ws)
    manifest_path = freeze(ws, tmp_path / "run" / "frozen", source_run="run")
    manifest = read_json(manifest_path)
    assert manifest["source_run"] == "run"
    assert manifest["shared_library"]["version"] == "packaged"
    assert {"SKILL.md", "skill.py", "shared/geometry.py"} <= set(manifest["files"])
    assert manifest["shared_library_intact"] is True
    frozen = tmp_path / "run" / "frozen"
    assert verify(frozen)["digest"] == manifest["digest"]

    test = create_workspace(tmp_path / "test" / "workspace", instruction="# test\n", phase="test",
                            knowledge_from=frozen)
    assert "def pitched_pick" in (test.skill / "skill.py").read_text()
    assert test.shared_version == "packaged" and test.receipt["shared_library"]["from_frozen"]
    assert "pitched_pick" in skillpack.parts((test.skill / "SKILL.md").read_text())["Plan"]
    assert not os.access(test.skill / "skill.py", os.W_OK)
    assert not os.access(test.skill / "SKILL.md", os.W_OK)
    assert not os.access(test.skill, os.W_OK)
    assert os.access(test.scratch, os.W_OK)
    with pytest.raises(PermissionError):
        test.write_text("skill/SKILL.md", "edited")

    set_writable(frozen)
    original = (frozen / "SKILL.md").read_text()
    (frozen / "SKILL.md").write_text("tampered")
    with pytest.raises(FrozenChanged) as err:
        verify(frozen)
    assert "SKILL.md" in err.value.diff["changed"]
    (frozen / "SKILL.md").write_text(original)
    verify(frozen)
    (frozen / "shared" / "extra.py").write_text("X = 1\n")
    with pytest.raises(FrozenChanged) as err:
        verify(frozen)
    assert err.value.diff["added"] == ["shared/extra.py"]


def test_seed_knowledge_replaces_but_keeps_shared(tmp_path):
    ws = practice_ws(tmp_path)
    write_skill(ws, code="A = 1\n")
    freeze(ws, tmp_path / "run" / "frozen", source_run="run")
    other = practice_ws(tmp_path, "other")
    other.write_text("skill/stale.md", "S = 1\n")
    receipt = seed_knowledge(other.root, tmp_path / "run" / "frozen")
    assert (other.skill / "skill.py").read_text() == "A = 1\n" and not (other.skill / "stale.md").exists()
    assert (other.shared / "geometry.py").is_file()
    assert set(receipt["files"]) == {"skill/SKILL.md", "skill/skill.py"}


def test_shared_library_override_on_seed(tmp_path):
    ws = practice_ws(tmp_path)
    freeze(ws, tmp_path / "run" / "frozen", source_run="run")
    external = tmp_path / "external"
    external.mkdir()
    (external / "custom.py").write_text("def custom():\n    return 1\n")
    cont = create_workspace(tmp_path / "c" / "workspace", instruction="x", phase="practice",
                            knowledge_from=tmp_path / "run" / "frozen", shared_library=external)
    assert cont.receipt["shared_library"]["source"] == str(external)
    assert cont.receipt["shared_library"]["replaced_frozen_copy"] is True
    assert (cont.shared / "custom.py").is_file()


def test_includes(tmp_path):
    ws = practice_ws(tmp_path)
    pairs = resolve_includes(ws.root, ["shared/geometry.py", "skill/skill.py", "./skill/skill.py", "knowin_agent:extra"],
                             builtins={"extra": "EXTRA = 2\n"})
    assert pairs == [("shared/geometry.py", None), ("skill/skill.py", None), ("knowin_agent:extra", "EXTRA = 2\n")]
    assert resolve_includes(ws.root, None) == []
    bad = ["skill/SKILL.md", "../workspace/skill/skill.py", "/etc/hosts", "shared/README.md", "scratch/x.py",
           "skills/x.py", "knowin_agent:nope", "shared/_hidden.py", "skill/other.py"]
    for entry in bad:
        with pytest.raises(IncludeError):
            resolve_includes(ws.root, [entry])
    with pytest.raises(IncludeError):
        resolve_includes(ws.root, "skill/skill.py")


def test_library_limits(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "a.py").write_text("A = 1\n")
    assert [p.name for p in check_library(lib)] == ["a.py"]
    (lib / "data.txt").write_text("x")
    with pytest.raises(ValueError, match=".py and .md"):
        check_library(lib)
    (lib / "data.txt").unlink()
    (lib / "sub").mkdir()
    with pytest.raises(ValueError, match="flat"):
        check_library(lib)
    (lib / "sub").rmdir()
    for i in range(40):
        (lib / f"m{i}.md").write_text("x")
    with pytest.raises(ValueError, match="too large"):
        check_library(lib)
    for i in range(40):
        (lib / f"m{i}.md").unlink()
    (lib / "big.md").write_text("x" * 400_001)
    with pytest.raises(ValueError, match="too large"):
        check_library(lib)
    (lib / "big.md").unlink()
    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    receipt = stage_library(ws_root, lib)
    assert receipt["files"].keys() == {"a.py"}
    with pytest.raises(ValueError, match="already exists"):
        stage_library(ws_root, lib)


def test_workspace_refuses_existing_dir(tmp_path):
    practice_ws(tmp_path)
    with pytest.raises(ValueError):
        practice_ws(tmp_path)
