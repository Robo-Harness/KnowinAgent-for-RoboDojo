from knowin_agent.evolution.traces import motion_health


def _row(*tracks):
    return {"tool": "exec", "result": {"tracks": list(tracks)}}


def test_motion_health_counts_endings_and_lists_failures():
    rows = [
        _row({"label": "move_to right", "result": {"status": "reached", "arm": "right"}},
             {"label": "gripper", "arms": ["right"], "result": {"commanded": 0.0, "holding": "yes"}}),
        _row({"label": "move_to right", "result": {"status": "dropped", "arm": "right", "position_error_mm": 80.0,
                                                    "path": "joint"}}),
        _row({"label": "gripper", "arms": ["left"], "result": {"commanded": 0.0, "holding": "no"}},
             {"label": "gripper", "arms": ["left"], "result": {"commanded": 1.0}},
             {"label": "move_to left", "result": {"status": "stalled", "arm": "left", "reason": "arm_not_following",
                                                   "path": "line"}}),
    ]
    health = motion_health(rows)
    assert health["counts"] == {"arm_not_following": 1, "closes": 2, "closes_on_nothing": 1, "moves": 3,
                                "moves_dropped": 1, "moves_reached": 1, "moves_stalled": 1}
    assert [(e["execution"], e["status"]) for e in health["events"]] == [
        (2, "dropped"), (3, "closed_on_nothing"), (3, "stalled")]
