"""Per-episode workspace (docs/INTERFACES.md, M4).

    workspace/
      instruction.md   read-only
      skill/           the task skill: SKILL.md (§1 Plan, §2 Measurement, §3 Recovery, §4 Functions,
                       §5 Evidence, appendix: shared library proposals) and skill.py; practice writable,
                       test read-only
      shared/          cross-task library, staged read-only from a version
      scratch/         temporary files, writable in both phases

skill.py and the shared library are preloaded into every program. The receipt (phase, seed knowledge hashes,
library version and hashes) is written next to the workspace, not inside it, so the agent never sees host
bookkeeping.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

from knowin_agent.workspace import knowledge, permissions, skillpack
from knowin_agent.workspace.files import read_json, sha256_file, tree_hashes, write_json

SKILL_DIR = "skill"
PLAN_TEMPLATE = """One page. Each row is one sub-goal. Numbers, scores and traces go in §5 Evidence.

| # | What | Verification | Recovery |
|---|------|--------------|----------|
|   | arm, object, from → to, heading, §4 function, native est. | image / holding / checkpoint that proves it | what to change if it fails |"""
CODE_TEMPLATE = '"""Task skill code: preloaded after the shared library into every program; see SKILL.md §4."""\n'


def skill_template(name: str = "task") -> str:
    return skillpack.compose({"name": name, "description": "", "functions": []}, "Skill", {"Plan": PLAN_TEMPLATE})


@dataclass
class Workspace:
    root: Path
    phase: str
    receipt: dict = field(default_factory=dict)

    @property
    def instruction(self) -> Path:
        return self.root / "instruction.md"

    @property
    def skill(self) -> Path:
        return self.root / SKILL_DIR

    @property
    def shared(self) -> Path:
        return self.root / knowledge.SHARED_REL

    @property
    def scratch(self) -> Path:
        return self.root / "scratch"

    @property
    def shared_version(self) -> Optional[str]:
        return (self.receipt.get("shared_library") or {}).get("version")

    def path(self, rel_path: Union[str, Path]) -> Path:
        return self.root / permissions.relative_path(self.root, rel_path)

    def assert_writable(self, rel_path: Union[str, Path]) -> Path:
        return permissions.assert_writable(self.root, rel_path, self.phase)

    def write_text(self, rel_path: Union[str, Path], text: str) -> Path:
        path = self.assert_writable(rel_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def shared_unchanged(self) -> bool:
        expected = (self.receipt.get("shared_library") or {}).get("files") or {}
        return tree_hashes(self.shared) == expected


def receipt_path_for(root: Path) -> Path:
    root = Path(root)
    return root.with_name(root.name + ".json")


def create_workspace(root: Union[str, Path], *, instruction: str, phase: str,
                     knowledge_from: Optional[Union[str, Path]] = None,
                     shared_library: Optional[Union[str, Path]] = None,
                     library_root: Optional[Union[str, Path]] = None,
                     templates: bool = True, receipt_path: Optional[Path] = None) -> Workspace:
    """Create a fresh workspace.

    knowledge_from: a frozen skill; it seeds skill/, and its shared-library copy is restored unless
    shared_library names a version to stage instead.
    """
    permissions.check_phase(phase)
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise ValueError(f"workspace already exists: {root}")
    for name in (SKILL_DIR, "scratch"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "instruction.md").write_text(instruction, encoding="utf-8")
    receipt: dict = {"phase": phase, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     "instruction_sha256": sha256_file(root / "instruction.md")}
    if knowledge_from:
        frozen = Path(knowledge_from)
        receipt["seed_knowledge"] = knowledge.seed_knowledge(root, frozen)
        manifest = read_json(frozen / "manifest.json", {}) or {}
        receipt["seed_knowledge"]["source_run"] = manifest.get("source_run")
    elif templates and phase == "practice":
        (root / SKILL_DIR / skillpack.SKILL_FILE).write_text(skill_template(), encoding="utf-8")
        (root / SKILL_DIR / skillpack.CODE_FILE).write_text(CODE_TEMPLATE, encoding="utf-8")
    if shared_library:
        receipt["shared_library"] = knowledge.stage_library(root, shared_library, root=library_root)
        if knowledge_from and knowledge.frozen_shared_dir(Path(knowledge_from)) is not None:
            receipt["shared_library"]["replaced_frozen_copy"] = True
    elif knowledge_from:
        restored = knowledge.restore_shared(root, Path(knowledge_from))
        if restored:
            receipt["shared_library"] = restored
    permissions.apply_permissions(root, phase)
    workspace = Workspace(root, phase, receipt)
    write_json(receipt_path or receipt_path_for(root), receipt)
    return workspace


def open_workspace(root: Union[str, Path], phase: Optional[str] = None) -> Workspace:
    root = Path(root)
    receipt = read_json(receipt_path_for(root), {}) or {}
    return Workspace(root, phase or receipt.get("phase", "practice"), receipt)
