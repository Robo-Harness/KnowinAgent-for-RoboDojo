"""Same-scene reset of the RoboDojo backend against a fake native env that mimics close + relaunch."""

from __future__ import annotations

import math

import numpy as np
import pytest

from knowin_agent.backends.robodojo import LayoutUnstable, RoboDojoBackend
from knowin_agent.runtime.backend import ArmCommand
from test_robodojo_backend import FakeApp, FakeCamera, FakeNative, hold, look_down_view


class UnStableError(Exception):
    pass


class FakeObsManager:
    """Native ObsManager.reset draws a new description each time."""

    def __init__(self):
        self.draws = 0
        self.reset()

    def reset(self):
        self.draws += 1
        self.instruction = [f"stack the blocks (paraphrase {self.draws})"]


class FakeRenderProduct:
    def __init__(self):
        self.destroyed = 0

    def destroy(self):
        self.destroyed += 1


class FakeCaptureManager:
    """Like TiledCaptureManager: destroy() destroys products but keeps the list; init appends."""

    def __init__(self):
        self.tiled_render_products: list[FakeRenderProduct] = []
        self.init_cameras()

    def init_cameras(self):
        self.tiled_render_products.extend(FakeRenderProduct() for _ in range(3))

    def destroy(self):
        for product in self.tiled_render_products:
            product.destroy()


class FakeMonitor:
    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1


class ResettableNative(FakeNative):
    def __init__(self, *args, unstable_on_reset=(), flagged_on_reset=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.obs_manager = FakeObsManager()
        self.capture_manager = FakeCaptureManager()
        self.episode_nums = 1
        self.launches = 1
        self.resets = 0
        self.calls: list = []
        self.unstable_on_reset = set(unstable_on_reset)
        self.flagged_on_reset = set(flagged_on_reset)

    def close(self):
        super().close()
        self.capture_manager.destroy()
        self.obs_manager.reset()
        self.calls.append("close")

    def reset(self, seed=None, options=None):
        self.calls.append(("reset", list(seed)))
        self.resets += 1
        if self.closed:
            self.closed = False
            self.launches += 1
            self.capture_manager.init_cameras()
            for i, camera in enumerate(self.camera_manager.cameras[0]):
                self.camera_manager.cameras[0][i] = FakeCamera(look_down_view([0.1 * i, 0.0, 1.5 + 0.1 * self.launches]))
        self.take_action_cnt = [0]
        self.end_flag, self.success, self.unstable_envs = [False], [True], set()
        self.joints = {arm: np.zeros(6) for arm in ("left", "right")}
        self.ee = {arm: self._fk(arm, self.joints[arm]) for arm in ("left", "right")}
        self.grip = {"left": 1.0, "right": 1.0}
        self.reward_manager.score = [0.0]
        self.obs_manager.reset()
        if self.resets in self.unstable_on_reset:
            raise UnStableError("All scene Unstable Error!")
        if self.resets in self.flagged_on_reset:
            self.unstable_envs.add(0)

    def run_reward(self):
        self.calls.append("run_reward")

    def get_obs(self):
        obs = super().get_obs()
        obs["instruction"] = self.obs_manager.instruction[0]
        return obs


def run_ticks(backend, n, gripper=None):
    outcome = None
    for _ in range(n):
        outcome = backend.step(hold(backend, gripper))
    return outcome


def test_backend_advertises_reset():
    assert RoboDojoBackend.supports_reset is True


def test_reset_follows_official_close_then_reset_with_same_layout():
    native = ResettableNative()
    backend = RoboDojoBackend.from_native(native, task="stack_blocks", seed=1_000_004)
    backend._monitor = monitor = FakeMonitor()
    run_ticks(backend, 2)
    obs = backend.reset()
    assert native.calls == ["close", ("reset", [4]), "run_reward"]
    assert native.launches == 2 and monitor.resets == 1
    assert obs.tick == 0 and backend.observe() is obs


def test_reset_renews_allowance_and_keeps_cumulative_ticks():
    native = ResettableNative(step_lim=3)
    native.reward_manager.score = [40.0]
    backend = RoboDojoBackend.from_native(native)
    assert run_ticks(backend, 3).reason == "action_limit"
    backend.reset()
    assert backend.budget().as_dict() == {"ticks_used": 0, "ticks_limit": 3, "ticks_remaining": 3}
    assert native.step_lim == 3
    run_ticks(backend, 2)
    evaluation = backend.evaluation()
    assert evaluation["native_steps"] == 2 and evaluation["cumulative_ticks"] == 5
    assert evaluation["resets"] == {
        "count": 1,
        "events": [{"reset": 1, "tick": 3, "cumulative_tick": 3, "previous_reason": "action_limit",
                    "previous_score": 40.0, "status": "ok"}],
    }
    assert any(c.startswith("same_scene_reset") for c in evaluation["non_official_conditions"])
    assert evaluation["episode_over"] is False and evaluation["reason"] is None


def test_reset_mid_episode_and_repeatedly():
    backend = RoboDojoBackend.from_native(ResettableNative(step_lim=10))
    run_ticks(backend, 4)
    backend.reset()
    run_ticks(backend, 1)
    backend.reset()
    events = backend.evaluation()["resets"]["events"]
    assert [(e["tick"], e["cumulative_tick"], e["previous_reason"]) for e in events] == [(4, 4, None), (1, 5, None)]
    assert backend.cumulative_ticks() == 5


def test_unlimited_budget_survives_reset():
    native = ResettableNative(step_lim=2)
    backend = RoboDojoBackend.from_native(native, official_action_limit=False)
    run_ticks(backend, 3)
    backend.reset()
    assert native.step_lim == math.inf and backend.budget().ticks_limit is None


def test_reset_restores_original_instruction():
    native = ResettableNative()
    backend = RoboDojoBackend.from_native(native)
    original = backend.instruction()
    assert original == "stack the blocks (paraphrase 1)"
    obs = backend.reset()
    assert native.obs_manager.draws == 3
    assert obs.instruction == backend.instruction() == original
    assert native.obs_manager.instruction == [original]


def test_reset_clears_gripper_command_memory():
    native = ResettableNative()
    backend = RoboDojoBackend.from_native(native)
    run_ticks(backend, 1, gripper=0.2)
    assert backend.observe().arms["left"].gripper_command == 0.2
    obs = backend.reset()
    for arm in ("left", "right"):
        assert obs.arms[arm].gripper_command == obs.arms[arm].gripper_opening == 1.0
    commands = hold(backend)
    commands["right"] = ArmCommand(commands["right"].ee_pose, 0.6)
    assert backend.step(commands).observation.arms["right"].gripper_command == 0.6


def test_reset_rereads_calibration_from_rebuilt_cameras():
    native = ResettableNative()
    backend = RoboDojoBackend.from_native(native, calibration=True)
    before = backend.observe().camera("head").extrinsics
    after = backend.reset().camera("head").extrinsics
    np.testing.assert_allclose(before[:3, 3], [0.0, 0.0, 1.5], atol=1e-12)
    np.testing.assert_allclose(after[:3, 3], [0.0, 0.0, 1.7])


def test_reset_discards_destroyed_render_products():
    native = ResettableNative()
    backend = RoboDojoBackend.from_native(native)
    first = list(native.capture_manager.tiled_render_products)
    backend.reset()
    backend.reset()
    assert all(p.destroyed == 1 for p in first)
    assert len(native.capture_manager.tiled_render_products) == 3


def test_unstable_replay_raises_and_blocks_the_backend():
    native = ResettableNative(unstable_on_reset={1})
    backend = RoboDojoBackend.from_native(native, task="stack_blocks", seed=2)
    run_ticks(backend, 1)
    with pytest.raises(LayoutUnstable, match=r"same-scene reset 1 of stack_blocks \(bank 0, ordinal 2\)"):
        backend.reset()
    evaluation = backend.evaluation()
    assert evaluation["resets"]["events"][0]["status"] == "failed"
    assert evaluation["reason"] == "unstable" and evaluation["episode_over"] is True
    with pytest.raises(RuntimeError, match="episode is over"):
        backend.step(hold(backend))
    with pytest.raises(RuntimeError, match="previous reset failed"):
        backend.reset()


def test_native_unstable_flag_after_reset_raises():
    backend = RoboDojoBackend.from_native(ResettableNative(flagged_on_reset={1}))
    with pytest.raises(LayoutUnstable, match="marked the replayed layout unstable"):
        backend.reset()


def test_reset_emits_frame_and_close_keeps_reset_record():
    frames = []
    native, app = ResettableNative(), FakeApp()
    backend = RoboDojoBackend.from_native(native, app, frame_sink=frames.append)
    run_ticks(backend, 1)
    backend.reset()
    assert len(frames) == 3 and frames[-1].tick == 0
    backend.close()
    assert native.closed and app.closed
    assert backend.evaluation()["resets"]["count"] == 1
    with pytest.raises(RuntimeError, match="closed"):
        backend.reset()
