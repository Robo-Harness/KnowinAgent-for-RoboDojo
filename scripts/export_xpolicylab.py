#!/usr/bin/env python3
"""Export tracked working-tree files into XPolicyLab's policy/KnowinAgent directory."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
ADAPTER = Path("xpolicylab/KnowinAgent")


def export(destination: Path) -> Path:
    target = destination.expanduser() / "policy" / "KnowinAgent"
    if target.is_symlink():
        raise ValueError(f"refusing existing symlink: {target}")
    target = target.resolve()
    if target == SOURCE or SOURCE in target.parents or target in SOURCE.parents:
        raise ValueError("export destination must be outside the source repository")
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing policy: {target}")

    tracked = subprocess.check_output(
        ["git", "-C", str(SOURCE), "ls-files", "--cached", "-z"],
    ).decode().split("\0")
    selected = []
    for name in filter(None, tracked):
        path = Path(name)
        if path.is_relative_to(ADAPTER):
            relative = path.relative_to(ADAPTER)
        elif path.parts[0] in {"knowin_agent", "knowledge", "docs"} or name in {"pyproject.toml", "NOTICE.md", "LICENSE"}:
            relative = path
        else:
            continue
        # Only reviewed, tracked source enters the bundle. Fail closed if a
        # future commit accidentally includes a cache or a private runtime file.
        if any(part in {".git", "__pycache__", ".pytest_cache", ".venv", "results", "runs", "credentials"}
               or part.startswith(".env") or part.endswith((".pyc", ".pyo"))
               for part in path.parts):
            raise ValueError(f"non-source file is tracked in export inputs: {path}")
        source = SOURCE / path
        if any(parent.is_symlink() for parent in (source, *source.parents) if parent != SOURCE):
            raise ValueError(f"symlinks are not export inputs: {path}")
        if not source.is_file():
            raise FileNotFoundError(f"tracked export input is missing: {path}")
        selected.append((source, relative))
    required = {Path(p) for p in ("README.md", "_paths.py", "deploy.py", "test_config.json", "pyproject.toml",
                                  "knowin_agent/__init__.py", "knowledge/index.json")}
    missing = required - {relative for _, relative in selected}
    if missing:
        raise ValueError(f"missing tracked export inputs (stage new source files first): {sorted(map(str, missing))}")

    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".KnowinAgent-export-", dir=target.parent))
    try:
        for source, relative in selected:
            output = staging / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, output)
        # mkdir claims the destination without replacing even an empty directory
        # created by another process while the bundle was being assembled.
        target.mkdir()
        for item in staging.iterdir():
            shutil.move(str(item), target / item.name)
    finally:
        shutil.rmtree(staging)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="XPolicyLab checkout or a new export root; policy/KnowinAgent is appended")
    args = parser.parse_args()
    try:
        result = export(args.destination)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"export failed: {exc}\n")
    print(result)


if __name__ == "__main__":
    main()
