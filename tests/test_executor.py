import numpy as np
import pytest

from knowin_agent.core.events import EventKind
from knowin_agent.core.geometry import Pose
from knowin_agent.runtime.executor import ArmBusy, TrackStatus
from knowin_agent.runtime.motion import move_flange


def _target(runtime, arm, dz):
    pose = runtime.obs.arms[arm].ee_pose
    return pose.with_position(pose.position + [0, 0, dz])


def test_two_single_arm_tracks_move_in_the_same_ticks(runtime, world):
    left_goal, right_goal = _target(runtime, "left", -0.1), _target(runtime, "right", -0.1)
    ex = runtime.executor
    a = ex.submit(["left"], lambda ctx: move_flange(ctx, "left", left_goal), label="L", owner="test")
    b = ex.submit(["right"], lambda ctx: move_flange(ctx, "right", right_goal), label="R", owner="test")
    ex.run([a, b])
    assert a.result["status"] == "reached" and b.result["status"] == "reached"
    moving = [log for log in world.commands_log
              if log["left"].ee_pose.xyz[2] < left_goal.xyz[2] + 0.09 and log["right"].ee_pose.xyz[2] < right_goal.xyz[2] + 0.09]
    assert moving, "both arms should receive motion commands in the same ticks"
    assert abs(a.finished_tick - b.finished_tick) <= 1


def test_busy_arm_fails_fast_or_queues_fifo(runtime):
    ex = runtime.executor
    goal = _target(runtime, "left", -0.05)
    first = ex.submit(["left"], lambda ctx: move_flange(ctx, "left", goal), label="first", owner="test")
    with pytest.raises(ArmBusy):
        ex.submit(["left"], lambda ctx: move_flange(ctx, "left", goal), label="second", owner="test")
    queued = ex.submit(["left"], lambda ctx: move_flange(ctx, "left", _target(runtime, "left", 0.0)),
                       label="queued", owner="test", queue=True)
    assert queued.status is TrackStatus.QUEUED
    ex.run([first, queued])
    assert first.finished_tick <= queued.started_tick


def test_bimanual_track_is_a_barrier(runtime):
    ex = runtime.executor
    goal = _target(runtime, "left", -0.05)
    left = ex.submit(["left"], lambda ctx: move_flange(ctx, "left", goal), label="left", owner="test")
    both = ex.submit(["left", "right"], lambda ctx: iter(()), label="both", owner="test", queue=True)
    right = ex.submit(["right"], lambda ctx: move_flange(ctx, "right", _target(runtime, "right", -0.05)),
                      label="right later", owner="test", queue=True)
    assert both.status is TrackStatus.QUEUED and right.status is TrackStatus.QUEUED
    ex.run([left, both, right])
    assert right.started_tick >= both.finished_tick


def test_completion_events_reach_each_consumer_once(runtime):
    goal = _target(runtime, "right", -0.05)
    track = runtime.executor.submit(["right"], lambda ctx: move_flange(ctx, "right", goal), label="go", owner="task")
    runtime.executor.run([track])
    events = runtime.bus.unseen("task")
    assert [e.kind for e in events] == [EventKind.TRACK_FINISHED]
    assert runtime.bus.unseen("task") == []
    assert len(runtime.bus.unseen("local")) == 1


def test_contact_stops_with_blocked(runtime):
    arm = "left"
    grasp = runtime.grasp_point(arm)
    below_table = np.array([grasp[0], grasp[1], 0.70])
    out = runtime.move_to(arm, below_table.tolist(), stop_on_contact=True, precision=True).data
    assert out["status"] == "blocked"


def test_async_move_then_wait(runtime):
    out = runtime.move_to("left", (runtime.grasp_point("left") + [0.05, 0, 0]).tolist(), wait=False).data
    assert out["status"] == "running"
    runtime.move_to("right", (runtime.grasp_point("right") + [-0.05, 0, 0]).tolist())
    waited = runtime.wait(tracks=[out["track"]]).data
    assert waited["tracks"][0]["status"] == "reached"
