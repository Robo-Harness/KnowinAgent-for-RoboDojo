"""Adapter boundaries; full websocket/raw/encoded checks use official XPolicyLab."""

import importlib.util
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

import deploy


def load_model(monkeypatch):
    # Keep the package's CPU suite independent of an installed XPolicyLab checkout.
    module = types.ModuleType("XPolicyLab.model_template")
    module.ModelTemplate = object
    monkeypatch.setitem(sys.modules, "XPolicyLab.model_template", module)
    spec = importlib.util.spec_from_file_location("knowin_submission_model", Path(deploy.HERE) / "model.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded.Model


def test_sim_dry_run_rejected_before_import_or_observation(monkeypatch):
    monkeypatch.setenv("EVAL_ENV_TYPE", "sim")
    monkeypatch.setenv("KNOWIN_AGENT_DRY_RUN", "1")
    with pytest.raises(RuntimeError, match="only permitted"):
        deploy.eval_one_episode(object(), object())
    with pytest.raises(RuntimeError, match="requires"):
        load_model(monkeypatch)({})


def test_sim_server_stays_noop(monkeypatch):
    monkeypatch.delenv("KNOWIN_AGENT_DRY_RUN", raising=False)
    monkeypatch.setenv("EVAL_ENV_TYPE", "sim")
    model = load_model(monkeypatch)({})
    model.update_obs({})
    with pytest.raises(RuntimeError, match="no served policy"):
        model.get_action()


def test_debug_assembly_and_hold_without_agent_or_perception(tmp_path, monkeypatch):
    monkeypatch.setenv("EVAL_ENV_TYPE", "debug")
    monkeypatch.setenv("KNOWIN_AGENT_TRACE_DIR", str(tmp_path))
    import knowin_agent.bridge.host as host
    import knowin_agent.perception.services as services

    def forbidden(*args, **kwargs):
        pytest.fail("debug must not launch a task Agent or perception request")

    monkeypatch.setattr(host, "run_hosted_episode", forbidden)
    monkeypatch.setattr(services.HttpSegmenter, "__init__", forbidden)
    monkeypatch.setattr(services.HttpPointDepth, "__init__", forbidden)
    model = load_model(monkeypatch)({})

    class DebugEnv:
        # Deliberately no task_name, native counters, end_flag, or simulator API.
        deploy_cfg = {"task_name": "stack_bowls"}
        episode_step = 0
        episode_step_limit = 2

        def is_episode_end(self):
            return self.episode_step >= self.episode_step_limit

        def get_obs(self):
            return {"vision": {"head": {"color": np.zeros((2, 2, 3), dtype=np.uint8)}},
                    "state": {"left_arm_joint_state": [1.0] * 6, "left_ee_joint_state": [0.5],
                              "right_arm_joint_state": [2.0] * 6, "right_ee_joint_state": [0.7],
                              "mobile": {"base_pose": [0.0] * 7}}}

        def take_action(self, action):
            expected = {key: value for key, value in self.get_obs()["state"].items() if key != "mobile"}
            assert action == expected
            self.episode_step += 1

    class Client:
        calls = []

        def call(self, func_name, obs=None):
            self.calls.append(func_name)
            return getattr(model, func_name)(obs) if obs is not None else getattr(model, func_name)()

    env, client = DebugEnv(), Client()
    deploy.eval_one_episode(env, client)
    assert client.calls == ["update_obs", "get_action"] * 2
    receipt_path, = tmp_path.glob("*/debug.json")
    receipt = json.loads(receipt_path.read_text())
    assert receipt["model_requests"] == receipt["perception_requests"] == 0
    assert receipt["scored"] is False and receipt["actions"] == 2
    assert (Path(receipt["workspace"]) / "shared" / "contact.py").is_file()


def test_debug_requires_official_decode_before_model(monkeypatch):
    monkeypatch.setenv("EVAL_ENV_TYPE", "debug")
    model = load_model(monkeypatch)({})
    with pytest.raises(ValueError, match="official decoded"):
        model.update_obs({"vision": {"head": {"color": b"encoded"}}, "state": {}})


def test_eval_supervisor_terminates_only_owned_group_without_wait_reentry(tmp_path):
    script = (deploy.HERE / "eval.sh").read_text()
    supervisor = script.split("<<'PY' &\n", 1)[1].split("\nPY\n", 1)[0]
    pid_file = tmp_path / "child.pid"
    child_code = f"import os,time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(30)"
    child_script = tmp_path / "owned.sh"
    child_script.write_text(f"exec {shlex.quote(sys.executable)} -c {shlex.quote(child_code)}\n")
    process = subprocess.Popen([sys.executable, "-c", supervisor, str(child_script)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    child_pid = None
    try:
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert pid_file.exists(), "owned child did not start"
        child_pid = int(pid_file.read_text())
        process.terminate()
        _, stderr = process.communicate(timeout=3)
        assert process.returncode == 0 and "Traceback" not in stderr
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if child_pid is not None:
            try:
                os.killpg(child_pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
