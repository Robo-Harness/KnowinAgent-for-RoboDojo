"""RoboDojo backend tests against a fake native env; no Isaac Sim needed."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from knowin_agent.backends.robodojo import (
    ArxKinematics,
    CalibrationError,
    FrameRecorder,
    RoboDojoBackend,
    arx_x5_profile,
    available_scenes,
    calibrate_cameras,
    decode_scene,
    encode_seed,
    read_score,
    write_videos,
)
from knowin_agent.backends.robodojo.native import NoPolicyClient, robodojo_cwd
from knowin_agent.core.geometry import Pose
from knowin_agent.runtime.backend import ArmCommand, Kinematics, RobotBackend
from knowin_agent.robot_model import kinematics as robot_model

SRC = Path(__file__).resolve().parents[1]
ROBODOJO_SOURCE = Path(os.environ.get("KNOWIN_AGENT_ROBODOJO_ROOT", "/nonexistent/robodojo"))
H, W = 48, 64
K = np.array([[50.0, 0.0, W / 2], [0.0, 50.0, H / 2], [0.0, 0.0, 1.0]])


def look_down_view(position) -> np.ndarray:
    """World-to-optical matrix of a camera at `position` looking straight down (+Z optical = world -z)."""
    r_cam_to_world = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    t = np.eye(4)
    t[:3, :3] = r_cam_to_world
    t[:3, 3] = position
    return np.linalg.inv(t)


class FakeCamera:
    def __init__(self, view, k=K, resolution=(W, H)):
        self.view, self.k, self.resolution = view, k, resolution

    def get_resolution(self):
        return self.resolution

    def get_intrinsics_matrix(self, device=None):
        return self.k

    def get_view_matrix_ros(self, device=None):
        return self.view


class FakeCameraManager:
    def __init__(self, names):
        self.camera_names = [list(names)]
        self.cameras = [[FakeCamera(look_down_view([0.1 * i, 0.0, 1.5])) for i, _ in enumerate(names)]]


class FakeRewardManager:
    def __init__(self):
        self.score = [0.0]

    def get_score(self):
        return list(self.score)


class PhysXBrokenError(Exception):
    pass


class FakeNative:
    """The subset of the native EvalEnv API the backend uses."""

    CAMERAS = ("cam_head", "cam_left_wrist", "cam_right_wrist")

    def __init__(self, step_lim=5, succeed_at=None, unstable_at=None, break_at=None, depth=False, partial=True):
        self.step_lim = step_lim
        self.take_action_cnt = [0]
        self.end_flag = [False]
        self.success = [True]
        self.unstable_envs: set[int] = set()
        self.reward_manager = FakeRewardManager()
        if partial:
            self.get_score = lambda: None
        self.succeed_at, self.unstable_at, self.break_at = succeed_at, unstable_at, break_at
        self.depth = depth
        self.actions: list[dict] = []
        self.closed = False
        self.joints = {arm: np.zeros(6) for arm in ("left", "right")}
        self.ee = {arm: self._fk(arm, self.joints[arm]) for arm in ("left", "right")}
        self.grip = {"left": 1.0, "right": 1.0}
        self.camera_manager = FakeCameraManager(self.CAMERAS)
        self.env_origins = np.zeros((1, 3))

    @staticmethod
    def _fk(arm, q):
        t = robot_model.fk(arm, q)
        return np.r_[t[:3, 3], robot_model.quat_wxyz(t[:3, :3])]

    def validate_action_dict(self, action):
        expected = {"left_ee_pose": 7, "right_ee_pose": 7, "left_ee_joint_state": 1, "right_ee_joint_state": 1,
                    "left_arm_joint_state": 6, "right_arm_joint_state": 6}
        unexpected = [k for k in action if k not in expected]
        if unexpected:
            raise ValueError(f"Unexpected state keys: {unexpected}")
        for key, value in action.items():
            if not isinstance(value, (np.ndarray, list, tuple)):
                raise TypeError(key)
            if np.asarray(value).shape != (expected[key],):
                raise ValueError(f"{key} dim mismatch")

    def get_action_type(self, action):
        types = {"ee" if k.endswith("_ee_pose") else "joint" for k in action if not k.endswith("_ee_joint_state")}
        if len(types) != 1:
            raise ValueError("cannot infer action type")
        return types.pop()

    def take_action(self, action):
        self.validate_action_dict(action)
        if self.take_action_cnt[0] == self.step_lim or self.end_flag[0]:
            return
        self.take_action_cnt[0] += 1
        n = self.take_action_cnt[0]
        if self.break_at == n:
            raise PhysXBrokenError({0})
        self.actions.append({k: np.array(v) for k, v in action.items()})
        for arm in ("left", "right"):
            self.ee[arm] = np.asarray(action[f"{arm}_ee_pose"], dtype=float)
            self.grip[arm] = float(np.clip(action[f"{arm}_ee_joint_state"][0], 0, 1))
        if self.unstable_at == n:
            self.unstable_envs.add(0)
        if self.succeed_at is not None and n >= self.succeed_at:
            self.end_flag[0], self.success[0] = True, True
        elif n >= self.step_lim:
            self.end_flag[0], self.success[0] = True, False

    def get_obs(self):
        vision = {}
        for i, name in enumerate(self.CAMERAS):
            rgb = np.full((H, W, 3), 40 * i + self.take_action_cnt[0], dtype=np.uint8)
            vision[name] = {"color": rgb, "shape": rgb.shape}
            if self.depth:
                vision[name]["depth"] = np.full((H, W), 0.5 + i, dtype=np.float32)
        state = {}
        for arm in ("left", "right"):
            state[f"{arm}_ee_pose"] = self.ee[arm].astype(np.float32)
            state[f"{arm}_arm_joint_state"] = self.joints[arm].astype(np.float32)
            state[f"{arm}_ee_joint_state"] = [self.grip[arm]]
        return {"vision": vision, "state": state, "action": {}, "instruction": "stack the blocks", "env_idx": 0}

    def close(self):
        self.closed = True


class FakeApp:
    closed = False

    def close(self):
        self.closed = True


def hold(backend, gripper=None) -> dict:
    obs = backend.observe()
    return {arm: ArmCommand(s.ee_pose, s.gripper_command if gripper is None else gripper) for arm, s in obs.arms.items()}


# --- observation / action conversion -------------------------------------------------------


def test_backend_satisfies_protocols():
    backend = RoboDojoBackend.from_native(FakeNative())
    assert isinstance(backend, RobotBackend)
    assert isinstance(backend.profile.kinematics, Kinematics)


def test_observation_conversion_uses_logical_cameras_and_state():
    native = FakeNative()
    backend = RoboDojoBackend.from_native(native, task="stack_blocks")
    obs = backend.observe()
    assert obs.tick == 0
    assert set(obs.cameras) == {"head", "left_wrist", "right_wrist"}
    head = obs.camera("head")
    assert head.name == "head" and head.rgb.shape == (H, W, 3) and head.rgb.dtype == np.uint8
    assert head.intrinsics is None and head.extrinsics is None and head.depth is None
    assert obs.instruction == backend.instruction() == "stack the blocks"
    for arm in ("left", "right"):
        state = obs.arms[arm]
        np.testing.assert_allclose(state.ee_pose.position, native.ee[arm][:3], atol=1e-6)
        assert state.ee_pose.errors_to(Pose.from_array(native.ee[arm]))[1] < 1e-6
        assert state.joints.shape == (6,)
        assert state.gripper_command == 1.0 and state.gripper_opening == 1.0
    assert backend.evaluation()["kinematics_check"]["left"]["fk_position_error_mm"] < 0.01


def test_calibration_inverts_ros_view_and_removes_env_origin():
    native = FakeNative()
    native.env_origins = np.array([[2.0, 0.0, 0.0]])
    backend = RoboDojoBackend.from_native(native, calibration=True)
    head = backend.observe().camera("head")
    np.testing.assert_allclose(head.intrinsics, K)
    expected = np.linalg.inv(native.camera_manager.cameras[0][0].view)
    expected[:3, 3] -= [2.0, 0.0, 0.0]
    np.testing.assert_allclose(head.extrinsics, expected, atol=1e-12)
    np.testing.assert_allclose(head.extrinsics[:3, 2], [0, 0, -1], atol=1e-12)
    assert any("camera_calibration" in c for c in backend.evaluation()["non_official_conditions"])


def test_calibration_rejects_bad_inputs():
    manager = FakeCameraManager(["cam_head"])
    rgb = {"cam_head": np.zeros((H, W, 3), np.uint8)}
    assert calibrate_cameras(manager, rgb)["cam_head"].size == (W, H)
    with pytest.raises(CalibrationError, match="resolution"):
        calibrate_cameras(manager, {"cam_head": np.zeros((H + 1, W, 3), np.uint8)})
    manager.cameras[0][0].k = K * np.nan
    with pytest.raises(CalibrationError, match="finite"):
        calibrate_cameras(manager, rgb)
    manager.cameras[0][0].k = K
    skewed = look_down_view([0, 0, 1])
    skewed[:3, :3] *= 1.1
    manager.cameras[0][0].view = skewed
    with pytest.raises(CalibrationError, match="orthonormal"):
        calibrate_cameras(manager, rgb)
    with pytest.raises(CalibrationError, match="not in the native camera manager"):
        calibrate_cameras(manager, {"cam_other": rgb["cam_head"]})


def test_native_depth_is_exposed_and_flagged():
    backend = RoboDojoBackend.from_native(FakeNative(depth=True), depth="native")
    depth = backend.observe().camera("left_wrist").depth
    assert depth.shape == (H, W) and depth.dtype == np.float32 and depth[0, 0] == pytest.approx(1.5)
    evaluation = backend.evaluation()
    assert evaluation["official_observation"] is False
    assert any(c.startswith("native_depth") for c in evaluation["non_official_conditions"])
    with pytest.raises(KeyError, match="depth"):
        RoboDojoBackend.from_native(FakeNative(depth=False), depth="native")
    with pytest.raises(ValueError):
        RoboDojoBackend.from_native(FakeNative(), depth="estimated")


def test_step_builds_native_ee_action_for_both_arms():
    native = FakeNative()
    backend = RoboDojoBackend.from_native(native)
    target = backend.observe().arms["left"].ee_pose.with_position([-0.30, -0.30, 0.95])
    commands = hold(backend)
    commands["left"] = ArmCommand(target, 0.25)
    outcome = backend.step(commands)
    action = native.actions[-1]
    assert set(action) == {"left_ee_pose", "right_ee_pose", "left_ee_joint_state", "right_ee_joint_state"}
    np.testing.assert_allclose(action["left_ee_pose"], target.array())
    np.testing.assert_allclose(action["left_ee_joint_state"], [0.25])
    assert action["right_ee_pose"].shape == (7,) and action["right_ee_joint_state"].shape == (1,)
    assert outcome.observation.tick == 1 and not outcome.episode_over and outcome.reason is None
    assert outcome.observation.arms["left"].gripper_command == 0.25
    assert backend.observe() is outcome.observation


def test_step_requires_a_command_for_every_arm():
    backend = RoboDojoBackend.from_native(FakeNative())
    with pytest.raises(ValueError, match="one command per arm"):
        backend.step({"left": hold(backend)["left"]})
    assert backend.budget().ticks_used == 0


# --- budget and episode end ----------------------------------------------------------------


def test_action_limit_ends_episode_with_native_step_lim_budget():
    backend = RoboDojoBackend.from_native(FakeNative(step_lim=3, partial=True))
    backend.native.reward_manager.score = [40.0]
    assert backend.budget().as_dict() == {"ticks_used": 0, "ticks_limit": 3, "ticks_remaining": 3}
    outcomes = [backend.step(hold(backend)) for _ in range(3)]
    assert [o.episode_over for o in outcomes] == [False, False, True]
    assert outcomes[-1].reason == "action_limit"
    assert backend.budget().remaining == 0
    evaluation = backend.evaluation()
    assert evaluation["score"] == 40.0 and evaluation["success"] is False and evaluation["ended"] is True
    assert evaluation["native_steps"] == 3 and evaluation["reason"] == "action_limit"
    with pytest.raises(RuntimeError, match="episode is over"):
        backend.step(hold(backend))


def test_task_ended_on_success_scores_100():
    backend = RoboDojoBackend.from_native(FakeNative(step_lim=10, succeed_at=2), task="stack_blocks", seed=1_000_004)
    assert not backend.step(hold(backend)).episode_over
    outcome = backend.step(hold(backend))
    assert outcome.episode_over and outcome.reason == "task_ended"
    evaluation = backend.evaluation()
    assert evaluation["score"] == 100.0 and evaluation["success"] is True
    assert (evaluation["bank"], evaluation["ordinal"], evaluation["policy_name"]) == (1, 4, "KnowinAgent")


def test_success_on_last_allowed_tick_is_task_ended():
    backend = RoboDojoBackend.from_native(FakeNative(step_lim=2, succeed_at=2))
    backend.step(hold(backend))
    assert backend.step(hold(backend)).reason == "task_ended"


def test_unstable_episode_is_over_and_excluded():
    backend = RoboDojoBackend.from_native(FakeNative(unstable_at=1))
    outcome = backend.step(hold(backend))
    assert outcome.episode_over and outcome.reason == "unstable"
    assert backend.evaluation()["excluded"] is True


def test_observation_failure_on_unstable_env_is_unstable():
    native = FakeNative(unstable_at=1)
    backend = RoboDojoBackend.from_native(native)
    native.get_obs = lambda: (_ for _ in ()).throw(np.linalg.LinAlgError("nan pose"))
    assert backend.step(hold(backend)).reason == "unstable"
    healthy = RoboDojoBackend.from_native(FakeNative())
    healthy.native.get_obs = native.get_obs
    with pytest.raises(np.linalg.LinAlgError):
        healthy.step(hold(healthy))


def test_physx_break_maps_to_unstable():
    backend = RoboDojoBackend.from_native(FakeNative(break_at=2))
    backend.step(hold(backend))
    outcome = backend.step(hold(backend))
    assert outcome.episode_over and outcome.reason == "unstable"
    assert "PhysXBrokenError" in backend.evaluation()["error"]


def test_unlimited_budget_is_non_official():
    native = FakeNative(step_lim=2)
    backend = RoboDojoBackend.from_native(native, official_action_limit=False)
    assert native.step_lim == math.inf and backend.budget().ticks_limit is None
    for _ in range(4):
        assert not backend.step(hold(backend)).episode_over
    evaluation = backend.evaluation()
    assert evaluation["native_step_limit"] == 2 and evaluation["official_action_limit"] is False
    assert any("unlimited_action_budget" in c for c in evaluation["non_official_conditions"])


def test_close_shuts_native_then_app_and_keeps_evaluation():
    native, app = FakeNative(step_lim=1), FakeApp()
    backend = RoboDojoBackend.from_native(native, app)
    backend.step(hold(backend))
    backend.close()
    assert native.closed and app.closed
    assert backend.evaluation()["reason"] == "action_limit"
    backend.close()


# --- scoring ------------------------------------------------------------------------------


def test_read_score_rules():
    native = FakeNative()
    native.reward_manager.score = [30.0]
    assert read_score(native) == {"score": 30.0, "success": False, "ended": False, "native_steps": 0}
    native.end_flag[0] = True
    native.success[0] = True
    assert read_score(native)["score"] == 100.0
    plain = FakeNative(partial=False)
    plain.reward_manager.score = [30.0]
    assert read_score(plain)["score"] == 0.0
    native.success[0] = False
    native.reward_manager.score = [150.0]
    with pytest.raises(ValueError, match="outside"):
        read_score(native)


# --- video --------------------------------------------------------------------------------


def test_frame_recorder_collects_ticks_and_writes(tmp_path):
    recorder = FrameRecorder(cameras=["head"])
    backend = RoboDojoBackend.from_native(FakeNative(step_lim=3), frame_sink=recorder)
    while not backend.step(hold(backend)).episode_over:
        pass
    assert list(recorder.frames) == ["head"] and len(recorder.frames["head"]) == 4
    written = recorder.write(tmp_path, prefix="ep0_")
    path = written["head"]
    assert path.exists()
    if path.is_dir():
        assert len(list(path.glob("*.png"))) == 4


def test_write_videos_skips_empty(tmp_path):
    assert write_videos({"head": []}, tmp_path) == {}


# --- layouts ------------------------------------------------------------------------------


def make_layouts(root: Path) -> None:
    for bank, names in {0: ["t_2", "t_10", "t_0", "t_1", "t_x_0", "u_0"], 1: ["t_5", "t_3"]}.items():
        directory = root / "Assets/Eval_Layout/RoboDojo/arx_x5" / str(bank)
        directory.mkdir(parents=True)
        for name in names:
            (directory / f"{name}.json").write_text("{}")


def test_layout_seeds_follow_native_numeric_order(tmp_path):
    make_layouts(tmp_path)
    assert decode_scene("t", 0, tmp_path)[2].name == "t_0.json"
    assert decode_scene("t", 3, tmp_path)[2].name == "t_10.json"
    bank, ordinal, path = decode_scene("t", 1_000_001, tmp_path)
    assert (bank, ordinal, path.name) == (1, 1, "t_5.json")
    assert available_scenes("t", tmp_path) == [0, 1, 2, 3, 1_000_000, 1_000_001]
    assert available_scenes("t_x", tmp_path) == [0]
    assert encode_seed(2, 7) == 2_000_007


def test_layout_errors(tmp_path, monkeypatch):
    make_layouts(tmp_path)
    with pytest.raises(ValueError, match="ordinal 4"):
        decode_scene("t", 4, tmp_path)
    with pytest.raises(ValueError, match="bank"):
        decode_scene("t", 3_000_000, tmp_path)
    with pytest.raises(ValueError):
        decode_scene("t", -1, tmp_path)
    with pytest.raises(ValueError):
        decode_scene("../t", 0, tmp_path)
    monkeypatch.delenv("KNOWIN_AGENT_ROBODOJO_ROOT", raising=False)
    with pytest.raises(RuntimeError, match="KNOWIN_AGENT_ROBODOJO_ROOT"):
        decode_scene("t", 0)
    monkeypatch.setenv("KNOWIN_AGENT_ROBODOJO_ROOT", str(tmp_path))
    assert decode_scene("t", 2)[1] == 2


# --- kinematics and profile ---------------------------------------------------------------


def test_fk_ik_round_trip():
    kin = ArxKinematics()
    q = np.array([0.2, 1.0, 1.2, -0.3, 0.2, 0.1])
    goal = kin.fk("right", q)
    solution = robot_model.best_solution("right", goal.matrix(), q + 0.15, offset=0.0, use_table_filter=False)
    assert solution.ok
    dp, da = kin.fk("right", np.array(solution.q)).errors_to(goal)
    assert dp < 0.002 and da < math.radians(1.0)


def test_reach_verdicts():
    kin = ArxKinematics()
    q0 = np.zeros(6)
    home = kin.fk("left", q0)
    np.testing.assert_allclose(home.rotation[:, 0], [0, 1, 0], atol=1e-3)
    near = kin.reach("left", home.with_position(home.position + [0.0, 0.0, 0.05]), q0, observed=home)
    assert near.reachable is True and near.joint_solution is not None and near.joint_travel_deg > 0
    far = kin.reach("left", home.with_position(home.position + [0.0, 2.0, 0.0]), q0)
    assert far.reachable is False and "chain length" in far.reason
    shifted = home.with_position(home.position + [0.05, 0.0, 0.0])
    assert kin.reach("left", home, q0, observed=shifted).reachable is None


def test_a_thin_part_descent_to_1mm_above_the_table_is_not_refused():
    # insert_key: right arm over the key bow, straight down at yaw 8.5.
    profile = arx_x5_profile(with_kinematics=False)
    rotation = profile.orientation(8.5, 90, 0)
    hover, grasp = np.eye(4), np.eye(4)
    hover[:3, :3] = grasp[:3, :3] = rotation
    hover[:3, 3] = [0.17075, -0.15003, 0.829]
    grasp[:3, 3] = [0.17075, -0.15003, profile.table_z + profile.fingertip_beyond_grasp_m + 0.001]
    start = robot_model.best_solution("right", hover, np.zeros(6))
    assert start.ok and not start.collides
    ways, why = robot_model.line_path("right", start.q, grasp)
    assert why is None and ways
    end = robot_model.fk("right", ways[-1])
    assert end[2, 3] + end[2, 0] * robot_model.TIP_OFFSET == pytest.approx(profile.table_z + 0.001, abs=0.003)


def test_profile_conventions():
    profile = arx_x5_profile(with_kinematics=False)
    assert profile.kinematics is None
    assert dict(profile.cameras) == {"head": "cam_head", "left_wrist": "cam_left_wrist", "right_wrist": "cam_right_wrist"}
    assert profile.grasp_offset == (0.145, 0.0, 0.0) and profile.table_z == 0.765 and profile.control_hz == 25
    np.testing.assert_allclose(profile.orientation(0, 90, 0) @ [1, 0, 0], [0, 0, -1], atol=1e-12)
    np.testing.assert_allclose(profile.orientation(0, 0, 0) @ [1, 0, 0], [0, 1, 0], atol=1e-12)
    np.testing.assert_allclose(profile.orientation(90, 0, 0) @ [1, 0, 0], [-1, 0, 0], atol=1e-12)
    assert profile.yaw_of(profile.orientation(30, 90, 0)) == pytest.approx(30.0)
    assert profile.in_workspace([0.0, -0.1, 0.8]) and not profile.in_workspace([0.0, -0.1, 0.5])
    home = robot_model.fk("left", np.zeros(6))
    np.testing.assert_allclose(profile.orientation(0, 0, 0), home[:3, :3], atol=1e-3)


# --- boot helpers -------------------------------------------------------------------------


def test_policy_client_stub_only_accepts_reset():
    client = NoPolicyClient(url="ws://unused")
    assert client.call(func_name="reset") is None
    with pytest.raises(RuntimeError, match="KnowinAgent supplies actions"):
        client.call(func_name="get_action", obs={})
    client.close()


def test_robodojo_cwd_restores(tmp_path):
    before = os.getcwd()
    with robodojo_cwd(tmp_path):
        assert Path(os.getcwd()).resolve() == tmp_path.resolve()
    assert os.getcwd() == before


def test_package_import_is_simulator_free():
    code = (
        "import sys; import knowin_agent.backends.robodojo; "
        "bad = [m for m in ('isaaclab', 'omni', 'isaacsim', 'omegaconf', 'torch', 'env', 'utils') if m in sys.modules]; "
        "print(bad)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONPATH": str(SRC)})
    assert out.stdout.strip() == "[]"


@pytest.mark.skipif(not (ROBODOJO_SOURCE / "src/eval_client/main.py").exists(), reason="RoboDojo source not present")
def test_env_cfg_matches_official_assembly_against_real_source():
    pytest.importorskip("omegaconf")
    script = f"""
import json
from pathlib import Path
from omegaconf import OmegaConf
from knowin_agent.backends.robodojo import native
root = Path({str(ROBODOJO_SOURCE)!r})
out = {{}}
with native.robodojo_cwd(root):
    native.prepare_process(root)
    for depth in (False, True):
        cfg = native.build_env_cfg("stack_blocks", 2, native_depth=depth, monitor_enabled=False, run_id="t")
        c = OmegaConf.to_container(cfg, resolve=True)
        out[str(depth)] = {{
            "num_envs": c["sim"]["scene"]["num_envs"], "sim_seed": c["sim"]["seed"],
            "bank": c["eval_cfg"]["seed"], "policy": c["eval_cfg"]["policy_name"],
            "deploy_policy": c["deploy_cfg"]["policy_name"], "eval_batch": c["eval_cfg"]["eval_batch"],
            "frequency": c["camera"]["default_frequency"], "vision_depth": c["eval_cfg"]["observation"]["vision"]["depth"],
            "depth_cams": sorted(n for n, a in c["camera"]["annotator"].items() if "distance_to_image_plane_capture" in a),
            "rgb_cams": sorted(n for n, a in c["camera"]["annotator"].items() if "rgb_capture" in a),
            "task_env": sorted(c["task_env"]),
        }}
    out["articulation"] = [native.task_has_articulation(root, t) for t in ("stack_blocks", "make_toast")]
print(json.dumps(out))
"""
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(SRC)})
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    plain, depth = out["False"], out["True"]
    assert plain["num_envs"] == 1 and plain["sim_seed"] == [0] and plain["bank"] == 2
    assert plain["policy"] == plain["deploy_policy"] == "KnowinAgent" and plain["eval_batch"] is False
    assert plain["frequency"] == 25 and plain["vision_depth"] is False and plain["depth_cams"] == []
    assert "Rigid" in plain["task_env"]
    assert depth["vision_depth"] is True
    assert depth["depth_cams"] == ["cam_head", "cam_left_wrist", "cam_right_wrist"]
    assert set(depth["depth_cams"]) <= set(depth["rgb_cams"])
    assert out["articulation"][0] is False
