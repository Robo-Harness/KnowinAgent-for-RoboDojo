import re
import shutil

import pytest

from knowin_agent.evolution import EpisodeSpec, FakeRunner
from knowin_agent.evolution.curate import CurationError, Curator, TaskEvidence
from knowin_agent.evolution.fakes import FakeCurationAgent
from knowin_agent.evolution.types import Budget
from knowin_agent.workspace import knowledge
from knowin_agent.workspace.files import read_json


@pytest.fixture
def library_root(tmp_path):
    """A new user-owned training registry, seeded from the packaged library."""
    root = tmp_path / "shared"
    shutil.copytree(knowledge.packaged_root(), root / "v1/library", ignore=shutil.ignore_patterns("__pycache__"))
    knowledge.register_version("v1", "published", root=root)
    return root


BANNED = re.compile("ev" + "o(?!lution)", re.I)


def task_evidence(tmp_path, task, seed):
    runner = FakeRunner(lambda spec, n, ws: 40.0 + n)
    practice = runner.run(EpisodeSpec(task, seed, "practice", shared_library="packaged", budget=Budget(4)),
                          tmp_path / f"{task}-p{seed}")
    test = runner.run(EpisodeSpec(task, seed + 100, "test", knowledge_from=practice.frozen_dir, budget=Budget(2)),
                      tmp_path / f"{task}-t{seed}")
    return TaskEvidence(practice.frozen_dir, [practice, test])


def test_curation_inputs_candidate_and_publish(tmp_path, library_root):
    tasks = {"stack_blocks": task_evidence(tmp_path, "stack_blocks", 1),
             "hang_mugs": task_evidence(tmp_path, "hang_mugs", 2)}
    agent = FakeCurationAgent()
    curator = Curator(agent, library_root=library_root)
    candidate = curator.curate("v1", tasks, tmp_path / "curation")
    ws = tmp_path / "curation" / "workspace"
    assert (ws / "current" / "geometry.py").is_file()
    usage = read_json(ws / "tasks" / "stack_blocks" / "usage.json")
    assert usage["shared_library"] == "packaged"
    assert [r["phase"] for r in usage["rows"]] == ["practice", "test"]
    assert usage["rows"][0]["calls"]["shared/guards.py"] == 4 and usage["rows"][0]["includes"] == {}
    assert usage["rows"][0]["best_score"] == 44.0 and usage["rows"][1]["score"] == 42.0
    assert "proposes a tolerance option" in (ws / "tasks" / "hang_mugs" / "skill" / "SKILL.md").read_text()
    instruction = (ws / "instruction.md").read_text()
    assert "Curate the next cross-task skill library (v1 -> next version)" in instruction
    assert "`exec`" in instruction and not BANNED.search(instruction)

    validation = read_json(candidate / "validation.json")
    assert validation["ok"], validation
    assert "Ran 1 test" in validation["tests"]["output"]
    assert set(validation["snippet"]) == {p.name for p in knowledge.packaged_root().glob("*.py")} | {"reserve.py"}
    assert read_json(candidate / "candidate.json")["base"] == "v1"

    published = curator.publish(candidate)
    assert published == library_root / "v2" and (published / "library" / "reserve.py").is_file()
    index = knowledge.load_versions(library_root)
    assert index["versions"]["v2"]["status"] == "published" and index["versions"]["v2"]["base"] == "v1"
    assert index["versions"]["v2"]["files"]["reserve.py"] == validation["files"]["reserve.py"]
    assert knowledge.latest_published(library_root) == "v2"
    assert knowledge.verify_versions(library_root) == {}
    with pytest.raises(CurationError, match="latest published version is v2"):
        curator.publish(candidate)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize("mutate, key", [
    (lambda ws: write(ws / "out/library/tower.py", "def stack_blocks_route():\n    return 'stack_blocks'\n"),
     "task_names"),
    (lambda ws: write(ws / "out/library/leak.py", "import os\n"), "snippet"),
    (lambda ws: write(ws / "out/tests/test_fail.py",
                      "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                      "        self.assertEqual(1, 2)\n"), "tests"),
    (lambda ws: write(ws / "out/library/notes.txt", "x"), "layout"),
])
def test_validation_failures_block_publish(tmp_path, library_root, mutate, key):
    curator = Curator(FakeCurationAgent(mutate), library_root=library_root,
                      task_names=["stack_blocks", "hang_mugs"])
    candidate = curator.curate("v1", {"stack_blocks": task_evidence(tmp_path, "stack_blocks", 1)},
                               tmp_path / "curation")
    checks = read_json(candidate / "validation.json")
    assert not checks["ok"]
    if key == "task_names":
        assert checks["task_names"] == ["stack_blocks"]
    elif key == "snippet":
        assert checks["snippet"]["leak.py"] != "ok"
    elif key == "tests":
        assert not checks["tests"]["ok"]
    else:
        assert checks["layout"]
    with pytest.raises(CurationError, match="validation failed"):
        curator.publish(candidate)
    assert knowledge.latest_published(library_root) == "v1"


def test_registered_external_candidate_can_be_published(library_root, tmp_path):
    curator = Curator(FakeCurationAgent(), library_root=library_root)
    candidate = curator.curate("v1", {"stack_blocks": task_evidence(tmp_path, "stack_blocks", 1)},
                               tmp_path / "curation")
    registered = library_root / "candidate"
    shutil.copytree(candidate, registered)
    knowledge.register_version("candidate", "candidate", root=library_root, base="v1")
    published = curator.publish(registered)
    assert published.name == "v2"
    assert knowledge.load_versions(library_root)["versions"]["candidate"]["published_as"] == "v2"
