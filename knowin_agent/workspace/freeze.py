"""Freeze a workspace skill/ (SKILL.md + skill.py, with the staged shared-library copy) into a skill pack, and
verify it.

manifest.json: schema, source run, shared-library version and per-file sha256 of the staged copy, the sha256 of
every frozen file, and one digest over all of them. Tests call verify() before and after each episode: frozen
knowledge that changed (edited, added or removed files) is rejected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from knowin_agent.workspace import skillpack
from knowin_agent.workspace.files import read_json, tree_hashes
from knowin_agent.workspace.knowledge import SHARED_REL
from knowin_agent.workspace.skillpack import MANIFEST, SCHEMA, FrozenChanged, digest

__all__ = ["FrozenChanged", "MANIFEST", "SCHEMA", "digest", "freeze", "freeze_pack", "load_manifest", "verify"]


def freeze_pack(frozen_dir: Union[str, Path], *, skill_md: str, skill_py: str, shared: Optional[Path] = None,
                source_run: str, library_version: Optional[str] = None, extra: Optional[dict] = None) -> Path:
    """Write a skill pack (and the shared-library copy it ran with); return the manifest path."""
    shared = Path(shared) if shared is not None and Path(shared).is_dir() else None
    library = None
    if shared is not None:
        library = {"version": library_version, "files": tree_hashes(shared, exclude=("__pycache__",))}
    return skillpack.write_pack(frozen_dir, skill_md, skill_py, source_run=source_run, shared=shared,
                                shared_library=library, extra=extra)


def freeze(workspace, frozen_dir: Union[str, Path], *, source_run: str,
           library_version: Optional[str] = None, extra: Optional[dict] = None) -> Path:
    """Freeze a workspace (a Workspace or its root path) after practice."""
    root = Path(getattr(workspace, "root", workspace))
    receipt = getattr(workspace, "receipt", None) or read_json(root.with_name(root.name + ".json"), {}) or {}
    library = receipt.get("shared_library") or {}
    version = library_version or library.get("version")
    shared = root / SHARED_REL
    payload = dict(extra or {})
    if library.get("files") is not None and shared.is_dir():
        payload["shared_library_intact"] = tree_hashes(shared) == library["files"]
    skill = root / "skill"
    read = lambda name: (skill / name).read_text(encoding="utf-8") if (skill / name).is_file() else ""
    return freeze_pack(frozen_dir, skill_md=read(skillpack.SKILL_FILE), skill_py=read(skillpack.CODE_FILE),
                       shared=shared if shared.is_dir() else None, source_run=source_run,
                       library_version=version, extra=payload)


def load_manifest(frozen_dir: Union[str, Path]) -> dict:
    manifest = read_json(Path(frozen_dir) / MANIFEST)
    if not manifest or manifest.get("schema") != SCHEMA:
        raise ValueError(f"not a frozen knowledge dir (missing or foreign {MANIFEST}): {frozen_dir}")
    return manifest


def verify(frozen_dir: Union[str, Path]) -> dict:
    """Return the manifest if every frozen file matches it; raise FrozenChanged otherwise."""
    load_manifest(frozen_dir)
    return skillpack.verify(frozen_dir)
