"""CPU orchestration contracts; these fixtures are not a real training validation."""

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from knowin_agent import training
from knowin_agent.workspace.freeze import freeze_pack, verify


def arguments(tmp_path, *extra):
    return training.parser().parse_args([
        "RoboDojo", "no-checkpoint", "arx_x5", "joint", "3", "2",
        "--task", "stack_bowls", "--out", str(tmp_path / "training"), *extra,
    ])


def test_training_config_explicit_budget_and_cold_start(tmp_path):
    args = arguments(tmp_path, "--practice-max-executions", "81", "--practice-wall-seconds", "1200",
                     "--video-stride", "4")
    config = training.practice_config(args)
    assert config["phase"] == "practice"
    assert "knowledge_from" not in config
    assert config["limits"]["max_executions"] == 81
    assert config["limits"]["wall_seconds"] == 1200
    assert config["backend"]["seed"] == 3
    assert "--/renderer/activeGpu=2" in config["backend"]["kit_args"]
    assert config["video_stride"] == 4
    command = training.review_command(args, config)
    assert command[command.index("--model") + 1] == config["switches"]["agent.model"]
    assert f'model_reasoning_effort="{config["switches"]["agent.effort"]}"' in command


def test_training_refuses_existing_output_and_assets(tmp_path, monkeypatch):
    args = arguments(tmp_path)
    args.out.mkdir()
    (args.out / "keep").write_text("existing evidence")
    monkeypatch.setattr(training.subprocess, "run", lambda *a, **kw: pytest.fail("must not launch"))
    with pytest.raises(FileExistsError, match="reuse"):
        training.train(args)
    assert (args.out / "keep").read_text() == "existing evidence"
    with pytest.raises(ValueError, match="outside"):
        training.external_output(training.POLICY_ROOT / "knowledge" / "new-training")
    link = tmp_path / "alias"
    link.symlink_to(training.POLICY_ROOT, target_is_directory=True)
    with pytest.raises(ValueError, match="outside"):
        training.external_output(link / "new-training")


def test_review_uses_practice_auth_home_without_shell_expansion(tmp_path, monkeypatch):
    home = tmp_path / "codex home"
    monkeypatch.setenv("KNOWIN_AGENT_CODEX_HOME", str(home))
    args = arguments(tmp_path)
    config = training.practice_config(args)
    command = training.review_command(args, config)
    assert command[:2] == ["env", f"CODEX_HOME={home}"]
    args.review_agent_command = "custom-review --flag 'literal $HOME'"
    assert training.review_command(args, config) == [
        "env", f"CODEX_HOME={home}", "custom-review", "--flag", "literal $HOME",
    ]


@pytest.mark.parametrize("flag,value", [("EVAL_ENV_TYPE", "debug"), ("KNOWIN_AGENT_DRY_RUN", "1")])
def test_training_rejects_dry_run_before_output(tmp_path, monkeypatch, flag, value):
    monkeypatch.setenv(flag, value)
    args = arguments(tmp_path)
    with pytest.raises(ValueError, match="real training"):
        training.train(args)
    assert not args.out.exists()


def test_training_child_failure_never_starts_review(tmp_path, monkeypatch):
    args = arguments(tmp_path)
    monkeypatch.setattr(training.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 9))
    with pytest.raises(RuntimeError, match="practice exited 9"):
        training.train(args)
    state = json.loads((args.out / "training.json").read_text())
    assert state["status"] == "failed" and state["practice_returncode"] == 9
    assert not (args.out / "review").exists()


def test_training_zero_exit_without_freeze_is_not_success(tmp_path, monkeypatch):
    args = arguments(tmp_path)
    monkeypatch.setattr(training.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 0))
    with pytest.raises(FileNotFoundError):
        training.train(args)
    assert not (args.out / "review").exists()
    assert json.loads((args.out / "training.json").read_text())["status"] == "failed"


def test_training_practice_then_real_reviewer_freeze_with_cpu_fixture(tmp_path, monkeypatch):
    # Only the expensive practice subprocess is stubbed. The existing Reviewer,
    # external command launcher, input protection, validation and freeze run here.
    script = tmp_path / "review_fixture.py"
    script.write_text(
        "from pathlib import Path\n"
        "Path('out/SKILL.md').write_text('# CPU fixture\\n' + ''.join(f'## {n}. {p}\\n\\nCPU fixture plan\\n\\n' "
        "for n, p in enumerate(['Plan', 'Measurement', 'Recovery', 'Functions', 'Evidence'], 1)))\n"
        "Path('out/REPORT.md').write_text('## Changes\\n| File | Evidence |\\n| --- | --- |\\n"
        "| §1 Plan | CPU orchestration fixture only |\\n')\n"
    )
    args = arguments(tmp_path, "--review-agent-command", shlex.join([sys.executable, str(script)]))
    calls = []

    def practice_child(argv, **kwargs):
        calls.append(argv)
        assert argv[1:4] == ["-m", "knowin_agent.cli", "host"]
        assert kwargs["env"]["CUDA_VISIBLE_DEVICES"] == "2"
        run = Path(argv[argv.index("--run-dir") + 1])
        freeze_pack(run / "frozen", skill_md="## 1. Plan\n\nCPU practice fixture only\n", skill_py="",
                    source_run="cpu-fixture")
        (run / "result.json").write_text(json.dumps({"frozen_dir": str(run / "frozen"),
                                                     "executions": 1, "stop_reason": "fixture"}))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(training.subprocess, "run", practice_child)
    merged = training.train(args)
    assert len(calls) == 1
    assert "CPU fixture plan" in (merged / "SKILL.md").read_text() and "SKILL.md" in verify(merged)["files"]
    state = json.loads((args.out / "training.json").read_text())
    assert state["status"] == "finished"
    assert state["practice_stop_reason"] == "fixture"
    review = json.loads((args.out / "review" / "review.json").read_text())
    assert review["status"] == "finished" and review["rc"] == 0


def test_training_cold_start_ignores_evaluation_only_knowledge_env(tmp_path, monkeypatch):
    monkeypatch.setenv("KNOWIN_AGENT_KNOWLEDGE_DIR", str(tmp_path / "missing-evaluation-assets"))
    config = training.practice_config(arguments(tmp_path))
    assert "knowledge_from" not in config
    assert config["switches"]["evolution.shared_library"] == "packaged"


def test_training_practice_config_works_without_adapter_on_pythonpath(tmp_path):
    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "from knowin_agent import training; "
        "args = training.parser().parse_args(['RoboDojo', 'no-checkpoint', 'arx_x5', 'joint', '0', '0', "
        "'--task', 'stack_bowls', '--out', sys.argv[2]]); "
        "cfg = training.practice_config(args); "
        "print(json.dumps({'phase': cfg['phase'], 'task': cfg['backend']['task']}))"
    )
    root = str(Path(__file__).resolve().parents[1])
    completed = subprocess.run([sys.executable, "-I", "-c", probe, root, str(tmp_path / "out")],
                               cwd=tmp_path, check=True, capture_output=True, text=True)
    assert json.loads(completed.stdout) == {"phase": "practice", "task": "stack_bowls"}
