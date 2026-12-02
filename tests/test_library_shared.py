import os
import re
import shutil
from pathlib import Path

import pytest

from knowin_agent.assembly import _shared_library, resolve_config
from knowin_agent.backends.mock import TABLE_Z
from knowin_agent.core.geometry import Pose
from knowin_agent.evolution.curate import Curator, CurationError
from knowin_agent.evolution.snippet import check_snippet
from knowin_agent.program.sandbox import Sandbox
from knowin_agent.program.session import ProgramSession
from knowin_agent.runtime.backend import Reach
from knowin_agent.workspace import create_workspace, knowledge, verify
from knowin_agent.workspace.files import read_json, tree_hashes

ROOT = knowledge.packaged_root()
PACKAGE = Path(__file__).resolve().parents[1]
ORDER = ("geometry", "guards", "perception", "held_object", "transfer", "contact", "origin", "wrist_view", "conveyor")


def test_packaged_manifest_matches_files():
    index = knowledge.load_versions(ROOT)
    assert set(index["versions"]) == {"packaged"}
    assert set(index["versions"]["packaged"]["files"]) == {f"{m}.{s}" for m in ORDER for s in ("py", "md")} | {"README.md"}
    assert knowledge.verify_versions(ROOT) == {}
    assert knowledge.published_versions(ROOT) == ["packaged"]
    assert knowledge.latest_published(ROOT) == "packaged"
    assert all(p.is_file() for p in ROOT.iterdir() if p.name != "__pycache__")


def test_packaged_library_is_includable():
    for path in knowledge.check_library(knowledge.library_dir("packaged")):
        if path.suffix == ".py":
            assert check_snippet(path.read_text(), path.name) == []


def test_packaged_library_cannot_be_published_over(tmp_path):
    with pytest.raises(ValueError, match="immutable"):
        knowledge.save_versions({}, ROOT)
    with pytest.raises(ValueError, match="immutable"):
        knowledge.register_version("v1", "published", root=ROOT)
    with pytest.raises(CurationError, match="immutable"):
        Curator(None).publish(tmp_path / "candidate")


def test_all_release_knowledge_loads_with_the_packaged_library(tmp_path, runtime):
    index = read_json(PACKAGE / "knowledge/index.json")
    assert index["task_count"] == len(index["tasks"]) == 54
    config, switches = resolve_config(read_json(PACKAGE / "xpolicylab/KnowinAgent/test_config.json"))
    for task, entry in index["tasks"].items():
        source = PACKAGE / "knowledge" / task
        assert sorted(p.name for p in source.iterdir()) == ["SKILL.md", "manifest.json", "skill.py"]
        manifest = verify(source)
        assert entry["digest"] == manifest["digest"]
        assert _shared_library(switches, str(source)) == "packaged"
        ws = create_workspace(tmp_path / task, instruction="check", phase="test", knowledge_from=source)
        assert ws.shared_version == "packaged"
        assert ws.shared_unchanged()
        assert tree_hashes(ws.shared) == knowledge.load_versions(ROOT)["versions"]["packaged"]["files"]
        assert not os.access(ws.shared / "geometry.py", os.W_OK)
        assert not os.access(ws.skill, os.W_OK)
        receipt = ProgramSession(runtime, workspace=ws.root, phase="test").execute("x = 1")
        assert receipt["ok"] and "failed" not in receipt["preload"], (task, receipt["preload"])
        assert receipt["preload"]["loaded"][-1] == "skill/skill.py"


def test_external_registry_remains_independent(tmp_path):
    external = tmp_path / "registry"
    shutil.copytree(ROOT, external / "v1/library", ignore=shutil.ignore_patterns("__pycache__"))
    entry = knowledge.register_version("v1", "published", root=external)
    assert entry["files"] == tree_hashes(ROOT, exclude=("__pycache__",))
    assert knowledge.verify_versions(external) == {}
    assert knowledge.latest_published(external) == "v1"
    assert knowledge.latest_published(ROOT) == "packaged"

def test_packaged_compiles_in_the_program_sandbox_in_include_order():
    sandbox = Sandbox()
    for module in ORDER:
        source = (ROOT / f"{module}.py").read_text()
        sandbox.run(sandbox.compile(source, f"shared/{module}.py"))
    assert callable(sandbox.globals["place_staged"]) and callable(sandbox.globals["return_home"])

class AlwaysReachable:
    def reach(self, arm, flange, joints):
        return Reach(True, "stub", joint_solution=[0.0] * 6, joint_travel_deg=12.0)

    def fk(self, arm, joints):
        return Pose.make([0, 0, 1], [1, 0, 0, 0])

def test_packaged_runs_against_the_program_api(runtime, world, tmp_path):
    """Smoke run on the mock backend: the library's calls match the real namespace signatures and results."""
    runtime.profile.kinematics = AlwaysReachable()
    workspace = tmp_path / "workspace"
    for name in ("shared", "skill", "scratch"):
        (workspace / name).mkdir(parents=True)
    for path in (ROOT).glob("*.py"):
        shutil.copy(path, workspace / "shared" / path.name)
    session = ProgramSession(runtime, workspace=workspace)
    receipt = session.execute("""
origin = capture_origin()
red = locate_near('red block', [-0.15, 0.10], tolerance=0.03)
pose = red['object_pose']
picked = pick_verified('left', pose, support_z=pose['top_z'] - pose['height_m'], label='red')
blue = locate('blue block')['object_pose']
target = release_target(blue['center_xyz'][:2], blue['top_z'], below_grasp_from_pick(picked, source_pose=pose))
placed = place_staged('left', target['xyz'], max_release_error_m=0.01, label='red')
home = return_home(origin)
push = push_stroke('right', [0.1, -0.2, TABLE_Z + 0.02], [0.15, -0.2, TABLE_Z + 0.02], yaw=0)
hold = hold_position(3)
print(red['status'], picked['status'], placed['status'], home['status'], push['status'], hold['status'])
""")
    assert receipt["ok"], receipt["error"]
    assert receipt["stdout"].split() == ["located", "lifted_unverified", "released_unverified", "at_origin",
                                         "stroke_complete", "held"]
    names = [c["name"] for c in receipt["checkpoints"]]
    assert len(names) == len(set(names)) and all(re.fullmatch(r"[A-Za-z0-9_-]{1,40}", n) for n in names)
    assert world.objects["red block"].center[2] > TABLE_Z + 0.04


def test_bytecode_cache_is_validated_and_never_staged(tmp_path):
    import py_compile

    library = tmp_path / "library"
    library.mkdir()
    (library / "helper.py").write_text("def helper():\n    return 1\n")
    py_compile.compile(str(library / "helper.py"), doraise=True)
    receipt = knowledge.stage_library(tmp_path / "workspace", library)
    assert set(receipt["files"]) == {"helper.py"}
    assert not (tmp_path / "workspace/shared/__pycache__").exists()
    (library / "other").mkdir()
    with pytest.raises(ValueError, match="flat level"):
        knowledge.check_library(library)
    (library / "other").rmdir()
    (library / "__pycache__/link.pyc").symlink_to(library / "helper.py")
    with pytest.raises(ValueError, match="regular .pyc"):
        knowledge.check_library(library)
