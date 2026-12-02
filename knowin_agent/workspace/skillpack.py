"""Task knowledge as one skill: SKILL.md (front matter + numbered parts) and skill.py, frozen with a manifest.

    <pack>/
      SKILL.md        ---\\nname: ...\\n---\\n# Title\\n## 1. Plan ... ## 5. Evidence\\n## Appendix: ...
      skill.py        task functions, preloaded after the shared library into every program
      shared/         optional: the exact shared-library copy the knowledge was trained with
      manifest.json   schema, task, source run, shared library, sha256 of every file and one digest

Parts are addressed by number and title (`§3 Recovery`), so tooling (review, retrieval) can read or replace one
part without re-parsing free text. Tests call verify() before and after each episode: a pack whose files changed
is rejected.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Optional, Union

from knowin_agent.workspace.files import copy_tree, read_json, set_read_only, sha256_file, tree_hashes, write_json

SKILL_FILE = "SKILL.md"
CODE_FILE = "skill.py"
SHARED_DIR = "shared"
MANIFEST = "manifest.json"
SCHEMA = "knowin_agent-skill/1"
PARTS = ("Plan", "Measurement", "Recovery", "Functions", "Evidence")
APPENDIX = "Shared library proposals"
FILES = (SKILL_FILE, CODE_FILE)

_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_HEADING = re.compile(r"^## (?:(\d+)\. (.+)|Appendix: (.+))$", re.M)


class FrozenChanged(RuntimeError):
    def __init__(self, frozen_dir: Path, diff: dict):
        self.frozen_dir, self.diff = Path(frozen_dir), diff
        parts = [f"{k}: {', '.join(v[:5])}{' …' if len(v) > 5 else ''}" for k, v in diff.items() if v]
        super().__init__(f"frozen knowledge changed in {frozen_dir} ({'; '.join(parts)})")


def digest(files: dict[str, str]) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(f"{rel}\0{files[rel]}\n".encode())
    return h.hexdigest()


def compose(meta: dict, title: str, parts: dict[str, str], appendix: Optional[str] = None) -> str:
    """SKILL.md text: front matter (one JSON value per key), the title, the parts in PARTS order, then the
    shared-library proposals appendix when there is one."""
    front = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in meta.items())
    body = [f"# {title}"]
    for number, name in enumerate(PARTS, 1):
        text = (parts.get(name) or "").strip()
        body.append(f"## {number}. {name}\n\n{text}" if text else f"## {number}. {name}\n\n(none)")
    if appendix and appendix.strip():
        body.append(f"## Appendix: {APPENDIX}\n\n{appendix.strip()}")
    return f"---\n{front}\n---\n" + "\n\n".join(body) + "\n"


def front_matter(text: str) -> dict:
    match = _FRONT.match(text)
    if not match:
        return {}
    meta = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        if key.strip():
            try:
                meta[key.strip()] = json.loads(value.strip())
            except ValueError:
                meta[key.strip()] = value.strip()
    return meta


def sections(text: str) -> dict[str, str]:
    """{part title or 'Appendix: <title>': body} of a SKILL.md, in document order."""
    body = _FRONT.sub("", text, count=1)
    marks = list(_HEADING.finditer(body))
    out = {}
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(body)
        key = mark.group(2).strip() if mark.group(2) else "Appendix: " + mark.group(3).strip()
        out[key] = body[mark.end():end].strip()
    return out


def parts(text: str) -> dict[str, str]:
    """{part title: body} of the numbered parts of a SKILL.md."""
    return {k: v for k, v in sections(text).items() if not k.startswith("Appendix: ")}


def appendix(text: str) -> str:
    return sections(text).get(f"Appendix: {APPENDIX}", "")


def title(text: str) -> str:
    match = re.search(r"^# (.+)$", _FRONT.sub("", text, count=1), re.M)
    return match.group(1).strip() if match else ""


def pack_files(pack_dir: Union[str, Path]) -> dict[str, str]:
    pack_dir = Path(pack_dir)
    files = {name: sha256_file(pack_dir / name) for name in FILES if (pack_dir / name).is_file()}
    if (pack_dir / SHARED_DIR).is_dir():
        files.update(tree_hashes(pack_dir / SHARED_DIR, prefix=f"{SHARED_DIR}/", exclude=("__pycache__",)))
    return files


def write_pack(pack_dir: Union[str, Path], skill_md: str, skill_py: str, *, source_run: str,
               shared: Optional[Path] = None, shared_library: Optional[dict] = None,
               extra: Optional[dict] = None) -> Path:
    """Write SKILL.md, skill.py (and a shared-library copy) and the manifest into an empty directory, read-only;
    return the manifest path."""
    from knowin_agent import __version__

    pack_dir = Path(pack_dir)
    if pack_dir.exists() and any(pack_dir.iterdir()):
        raise ValueError(f"skill pack dir is not empty: {pack_dir}")
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / SKILL_FILE).write_text(skill_md, encoding="utf-8")
    (pack_dir / CODE_FILE).write_text(skill_py, encoding="utf-8")
    if shared is not None and Path(shared).is_dir():
        copy_tree(Path(shared), pack_dir / SHARED_DIR, exclude=("__pycache__",))
    meta = front_matter(skill_md)
    files = pack_files(pack_dir)
    manifest = {"schema": SCHEMA, "system_version": __version__, "task": meta.get("name"),
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "source_run": source_run,
                "shared_library": shared_library, "files": files, "digest": digest(files), **(extra or {})}
    path = pack_dir / MANIFEST
    write_json(path, manifest)
    set_read_only(pack_dir)
    return path


def freeze(skill_dir: Union[str, Path], frozen_dir: Union[str, Path], *, source_run: str,
           shared: Optional[Path] = None, shared_library: Optional[dict] = None,
           extra: Optional[dict] = None) -> Path:
    """Freeze a workspace skill/ directory after practice."""
    skill_dir = Path(skill_dir)
    read = lambda name: (skill_dir / name).read_text(encoding="utf-8") if (skill_dir / name).is_file() else ""
    return write_pack(frozen_dir, read(SKILL_FILE), read(CODE_FILE), source_run=source_run, shared=shared,
                      shared_library=shared_library, extra=extra)


def load_manifest(pack_dir: Union[str, Path]) -> dict:
    manifest = read_json(Path(pack_dir) / MANIFEST)
    if not manifest or manifest.get("schema") != SCHEMA:
        raise ValueError(f"not a frozen skill pack (missing or foreign {MANIFEST}): {pack_dir}")
    return manifest


def verify(pack_dir: Union[str, Path]) -> dict:
    """Return the manifest if every file matches it; raise FrozenChanged otherwise."""
    manifest = load_manifest(pack_dir)
    expected = manifest.get("files") or {}
    actual = pack_files(pack_dir)
    stray = sorted(p.name for p in Path(pack_dir).iterdir() if p.name not in (*FILES, SHARED_DIR, MANIFEST))
    diff = {"changed": sorted(k for k in expected if k in actual and actual[k] != expected[k]),
            "missing": sorted(k for k in expected if k not in actual),
            "added": sorted(k for k in actual if k not in expected) + stray}
    if digest(expected) != manifest.get("digest"):
        diff["manifest"] = ["digest mismatch"]
    if any(diff.values()):
        raise FrozenChanged(pack_dir, diff)
    return manifest
