"""Resolve the include list of an `exec` submission.

skill/skill.py and the shared library (shared/*.py) are preloaded into every program, so including them loads
nothing and is reported as preloaded. What still loads, in the order given (duplicates keep their first
position):
  knowin_agent:<module>     a built-in library module (source text from knowin_agent/library/builtin/<module>.py,
                            or registered by the program layer with register_builtin)
Anything else (scratch, other suffixes, absolute paths, '..', links out of the workspace) is refused.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping, Optional, Union

from knowin_agent.workspace.permissions import relative_path

BUILTIN_PREFIX = "knowin_agent:"
BUILTIN_DIR = Path(__file__).resolve().parents[1] / "library" / "builtin"
MAX_INCLUDES = 32
MAX_INCLUDE_BYTES = 400_000
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]*\.py")
MODULE_NAME = re.compile(r"[a-z][a-z0-9_]*")

Provider = Union[str, Path, Callable[[], str]]
_registry: dict[str, Provider] = {}
_lock = threading.Lock()


class IncludeError(ValueError):
    pass


def register_builtin(name: str, source: Provider) -> None:
    """Register `knowin_agent:<name>`: source text, a file path, or a zero-argument callable returning text."""
    key = name[len(BUILTIN_PREFIX):] if name.startswith(BUILTIN_PREFIX) else name
    if not MODULE_NAME.fullmatch(key):
        raise ValueError(f"invalid built-in module name: {name!r}")
    with _lock:
        _registry[key] = source


def builtin_modules(extra: Optional[Mapping[str, Provider]] = None) -> dict[str, Provider]:
    """Available built-in modules keyed without the `knowin_agent:` prefix."""
    found: dict[str, Provider] = {}
    if BUILTIN_DIR.is_dir():
        for path in sorted(BUILTIN_DIR.glob("*.py")):
            if MODULE_NAME.fullmatch(path.stem):
                found[path.stem] = path
    with _lock:
        found.update(_registry)
    for name, provider in (extra or {}).items():
        found[name[len(BUILTIN_PREFIX):] if name.startswith(BUILTIN_PREFIX) else name] = provider
    return found


def _builtin_source(provider: Provider) -> str:
    if callable(provider):
        return provider()
    if isinstance(provider, Path):
        return provider.read_text(encoding="utf-8")
    return str(provider)


def is_preloaded(rel: str) -> bool:
    """skill/skill.py or shared/<name>.py."""
    parts = PurePosixPath(rel).parts
    return (parts == ("skill", "skill.py") or (len(parts) == 2 and parts[0] == "shared")) and \
        bool(FILE_NAME.fullmatch(parts[-1]))


def resolve_includes(workspace: Union[str, Path], include: Optional[Iterable[str]], *,
                     builtins: Optional[Mapping[str, Provider]] = None) -> list[tuple[str, Optional[str]]]:
    """(name, source) per entry in order; source None for a preloaded file."""
    if include is None:
        return []
    if isinstance(include, (str, bytes)) or not all(isinstance(i, str) for i in include):
        raise IncludeError("include must be a list of strings")
    entries = [i.strip() for i in include]
    if len(entries) > MAX_INCLUDES:
        raise IncludeError(f"at most {MAX_INCLUDES} includes per submission")
    root = Path(workspace)
    modules = None
    out, seen, total = [], set(), 0
    for entry in entries:
        if entry.startswith(BUILTIN_PREFIX):
            key = entry[len(BUILTIN_PREFIX):]
            modules = builtin_modules(builtins) if modules is None else modules
            if key not in modules:
                raise IncludeError(f"unknown built-in module {entry!r}; available: "
                                   f"{sorted(BUILTIN_PREFIX + m for m in modules) or 'none'}")
            name, source = BUILTIN_PREFIX + key, _builtin_source(modules[key])
        else:
            try:
                rel = relative_path(root, entry)
            except PermissionError as exc:
                raise IncludeError(str(exc)) from None
            if not is_preloaded(rel):
                raise IncludeError(f"cannot include {entry!r}: skill/skill.py and shared/<name>.py are preloaded; "
                                   f"only knowin_agent:<module> is includable")
            name, source = rel, None
        if name in seen:
            continue
        seen.add(name)
        if source is not None:
            total += len(source.encode("utf-8"))
            if total > MAX_INCLUDE_BYTES:
                raise IncludeError(f"included sources exceed {MAX_INCLUDE_BYTES} bytes")
        out.append((name, source))
    return out
