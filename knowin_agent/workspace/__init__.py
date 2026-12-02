"""Per-episode workspaces: layout, the task skill pack, phase permissions, freezing and library staging."""

from knowin_agent.workspace.freeze import FrozenChanged, freeze, freeze_pack, load_manifest, verify
from knowin_agent.workspace.includes import IncludeError, register_builtin, resolve_includes
from knowin_agent.workspace.knowledge import (LIBRARY_MAX_BYTES, LIBRARY_MAX_FILES, check_library, latest_published,
                                      library_dir, library_root, load_versions, register_version,
                                      seed_knowledge, stage_library)
from knowin_agent.workspace.layout import SKILL_DIR, Workspace, create_workspace, open_workspace
from knowin_agent.workspace.permissions import apply_permissions, assert_writable

__all__ = [
    "FrozenChanged", "IncludeError", "LIBRARY_MAX_BYTES", "LIBRARY_MAX_FILES", "SKILL_DIR", "Workspace",
    "apply_permissions", "assert_writable", "check_library", "create_workspace", "freeze", "freeze_pack",
    "latest_published", "library_dir", "library_root", "load_manifest", "load_versions", "open_workspace",
    "register_builtin", "register_version", "resolve_includes", "seed_knowledge", "stage_library", "verify",
]
