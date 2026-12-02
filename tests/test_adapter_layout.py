"""Development and standalone export contracts; no model or simulator is started."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "xpolicylab/KnowinAgent"
EXPORT = ROOT / "scripts/export_xpolicylab.py"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    destination = tmp_path_factory.mktemp("xpolicylab-export")
    subprocess.run([sys.executable, str(EXPORT), str(destination)], check=True, capture_output=True, text=True)
    return destination / "policy/KnowinAgent"


@pytest.mark.parametrize("layout", ["development", "export"])
def test_adapter_and_training_locate_resources_from_unrelated_cwd(layout, bundle, tmp_path):
    adapter = ADAPTER if layout == "development" else bundle
    package = ROOT if layout == "development" else bundle
    # -I ignores inherited PYTHONPATH. The explicit import assertions prevent an
    # editable installation of the development copy masking a broken export.
    probe = '''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import deploy
deploy._harness_on_path()
import knowin_agent
from knowin_agent import training
args = training.parser().parse_args([
    'RoboDojo', 'no-checkpoint', 'arx_x5', 'joint', '0', '0',
    '--task', 'stack_bowls', '--out', sys.argv[2],
])
config = deploy.episode_config('stack_bowls')
practice = training.practice_config(args)
print(json.dumps({
    'package': str(Path(knowin_agent.__file__).resolve().parent.parent),
    'pythonpath': config['agent']['pythonpath'],
    'knowledge': config.get('knowledge_from'),
    'config': str(deploy.CONFIG),
    'training_root': str(training.POLICY_ROOT),
    'practice_pythonpath': practice['agent']['pythonpath'],
}))
'''
    result = subprocess.run([sys.executable, "-I", "-c", probe, str(adapter), str(tmp_path / "training")],
                            cwd=tmp_path, check=True, capture_output=True, text=True)
    receipt = json.loads(result.stdout)
    assert receipt == {
        "package": str(package), "pythonpath": str(package),
        "knowledge": str(package / "knowledge/stack_bowls"),
        "config": str(adapter / "test_config.json"), "training_root": str(package),
        "practice_pythonpath": str(package),
    }
    result = subprocess.run(["bash", str(adapter / "train.sh"), "--help"], cwd=tmp_path,
                            env={**os.environ, "KNOWIN_AGENT_PYTHON": sys.executable, "PYTHONPATH": ""},
                            check=True, capture_output=True, text=True)
    assert "--practice-max-executions" in result.stdout


def test_export_preserves_all_tracked_runtime_resources_and_config(bundle):
    paths = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-z", "knowin_agent", "knowledge", "docs"],
    ).decode().split("\0")
    expected = {Path(name) for name in paths if name}
    actual = {path.relative_to(bundle) for dirname in ("knowin_agent", "knowledge", "docs")
              for path in (bundle / dirname).rglob("*") if path.is_file()
              and "__pycache__" not in path.parts}
    assert actual == expected
    # Include Python helpers, prompts, recipes, manifests and rig constants.
    for relative in sorted(expected):
        assert (bundle / relative).read_bytes() == (ROOT / relative).read_bytes(), relative
    assert (bundle / "test_config.json").read_bytes() == (ADAPTER / "test_config.json").read_bytes()
    for name in ("NOTICE.md", "LICENSE"):
        if (ROOT / name).is_file():
            assert (bundle / name).read_bytes() == (ROOT / name).read_bytes()
        else:
            assert not (bundle / name).exists()
    assert (bundle / "pyproject.toml").read_bytes() == (ROOT / "pyproject.toml").read_bytes()
    assert not (bundle / ".git").exists()
    assert not (bundle / "tests").exists()
    assert not (bundle / "build").exists()


def test_export_refuses_existing_target_and_source_alias(bundle, tmp_path):
    marker = bundle / "keep.txt"
    marker.write_text("existing export")
    result = subprocess.run([sys.executable, str(EXPORT), str(bundle.parents[1])], capture_output=True, text=True)
    assert result.returncode == 2 and "refusing to overwrite" in result.stderr
    assert marker.read_text() == "existing export"
    alias = tmp_path / "source-alias"
    alias.symlink_to(ROOT, target_is_directory=True)
    result = subprocess.run([sys.executable, str(EXPORT), str(alias)], capture_output=True, text=True)
    assert result.returncode == 2 and "outside the source" in result.stderr


def test_adapter_shipped_knowledge_and_explicit_frozen_override(tmp_path, monkeypatch):
    import deploy
    from knowin_agent.assembly import assemble
    from knowin_agent.backends.mock import demo_world
    from knowin_agent.workspace import create_workspace, freeze

    monkeypatch.delenv("KNOWIN_AGENT_KNOWLEDGE_DIR", raising=False)
    for task in ("stack_bowls", "stack_bowls_random"):
        assert deploy.knowledge_dir(task) == ROOT / "knowledge" / task
        assert deploy.episode_config(task)["knowledge_from"] == str(ROOT / "knowledge" / task)
    with pytest.raises(FileNotFoundError, match="no KnowinAgent knowledge"):
        deploy.knowledge_dir("unlisted_task")
    source = create_workspace(tmp_path / "practice", instruction="synthetic task", phase="practice")
    source.write_text("skill/skill.py", "def example(value):\n    return value + 1\n")
    source.write_text("skill/SKILL.md", "# Invented CPU fixture\n")
    frozen = tmp_path / "frozen"
    freeze(source, frozen, source_run="synthetic-fixture")
    monkeypatch.setenv("KNOWIN_AGENT_KNOWLEDGE_DIR", str(frozen))
    config = deploy.episode_config("synthetic_task")
    assert config["knowledge_from"] == str(frozen)
    config["perception"] = {"depth": "none"}
    backend = demo_world()
    try:
        kit = assemble(config, tmp_path / "test", backend=backend)
        result = kit.program.execute("print(example(4))")
        assert result["ok"] and result["stdout"].strip() == "5"
    finally:
        backend.close()
    monkeypatch.setenv("KNOWIN_AGENT_KNOWLEDGE_DIR", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="not a frozen knowledge dir"):
        deploy.episode_config("synthetic_task")
