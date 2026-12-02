import json

import pytest

from knowin_agent.core.recorder import RunRecorder
from knowin_agent.experiments import results
from knowin_agent.experiments.manifest import (ManifestError, collect, harness_digest, manifest_paths, read_manifest,
                                       tree_digest, write_manifest)
from knowin_agent.experiments.switches import resolve


def synthetic_run(run_dir, *, score=15.0, success=False, with_llm_calls=True):
    rec = RunRecorder(run_dir, save_images=False)
    rec.write_json("config.json", {"backend": {"task": "stack_blocks"}})
    rec.record("episode", phase="start", instruction="stack the blocks")
    rec.record("tool_calls", scope="task", tool="exec", arguments={"code": "pick('red')"}, ok=True,
               result={"ok": True, "tracks": [{"arm": "left", "async": True}, {"arm": "right", "async": False}]})
    rec.record("tool_calls", scope="task", tool="move_to", arguments={"arm": "left", "wait": False}, ok=True,
               status="running", result={"status": "running"})
    rec.record("tool_calls", scope="task", tool="move_to", arguments={"arm": "right"}, ok=False, status="stalled",
               result={"status": "stalled"})
    rec.record("tool_calls", scope="task", tool="exec", arguments={"code": "place()"}, ok=False,
               result={"ok": False, "interruption": {"kind": "over_budget"}})
    rec.record("tool_calls", scope="local", delegation="d1", tool="nudge", arguments={}, ok=True,
               result={"status": "done"})
    rec.record("delegations", delegation="d1", phase="open", tick=10, contract={})
    rec.record("delegations", delegation="d1", phase="return", tick=30, report={"status": "success"})
    rec.record("events", kind="model_error", error="timeout")
    rec.record("events", kind="stuck", detail="same command twice")
    if with_llm_calls:
        rec.record("llm_calls", scope="task", usage={"prompt_tokens": 1000, "completion_tokens": 50,
                                                      "prompt_tokens_details": {"cached_tokens": 800}})
        rec.record("llm_calls", scope="local", usage={"prompt_tokens": 200, "completion_tokens": 20})
    end = {"stop_reason": "finished", "decisions": {"task": 4, "local": 1, "total": 5}, "wall_seconds": 321.5,
           "budget": {"ticks_used": 400, "ticks_limit": 550, "ticks_remaining": 150},
           "usage": {"task": {"prompt_tokens": 1000, "completion_tokens": 50}},
           "evaluation_host_only": {"score": score, "success": success, "native_steps": 401,
                                    "native_step_limit": 550, "excluded": False}}
    rec.record("episode", phase="end", **end)
    rec.write_json("result.json", end)
    return run_dir


IDENTITY = {"run_id": "r1", "task": "stack_blocks", "phase": "test", "parent_run": "p0", "pipeline_id": "pipe",
            "round": 2, "experiment": "20261030000000000000_c_stack_blocks--test-s1"}
SCENE = {"split": "test-dev", "seed": 1_000_003}


def test_collect_from_tables(tmp_path):
    stats = collect(synthetic_run(tmp_path / "run"))
    process = stats["process"]
    assert process["tool_calls"] == {"total": 5, "failed": 2, "by_tool": {"exec": 2, "move_to": 2, "nudge": 1},
                                     "by_scope": {"local": 1, "task": 4}}
    assert process["delegations"] == 1 and process["delegation_returns"] == {"success": 1}
    assert process["async_tracks"] == 2
    assert process["stalls"] == 2, "one stalled tool call and one stuck event"
    assert process["over_budget_refusals"] == 1 and process["model_errors"] == 1
    assert process["stop_reason"] == "finished"
    assert stats["results"] == {"score": 15.0, "success": False, "excluded": False}
    costs = stats["costs"]
    assert (costs["native_steps"], costs["native_step_limit"], costs["executions"]) == (401, 550, 2)
    assert costs["tokens"] == {"input": 1200, "cached": 800, "output": 70}
    assert costs["wall_seconds"] == 321.5 and costs["decisions"]["total"] == 5


def test_collect_token_fallbacks(tmp_path):
    stats = collect(synthetic_run(tmp_path / "run", with_llm_calls=False))
    assert stats["costs"]["tokens"] == {"input": 1000, "cached": "unknown", "output": 50}
    empty = collect(tmp_path / "empty")
    assert empty["costs"]["tokens"] == "unknown" and empty["results"]["score"] is None
    assert empty["process"]["tool_calls"]["total"] == 0


def test_write_manifest_contents(tmp_path):
    run = synthetic_run(tmp_path / "run")
    path = write_manifest(run, identity=IDENTITY, switches=resolve("clean-submission"), profile="clean-submission",
                          library_version="v2", knowledge_source="frozen/abc", scene=SCENE,
                          brief={"parts": ["scoring/_common.md"]}, costs={"executions": 7})
    manifest = json.loads(path.read_text())
    assert path.name == "manifest.json" and manifest["schema"] == "knowin_agent.manifest/1"
    assert manifest["identity"] == IDENTITY and manifest["profile"] == "clean-submission"
    assert manifest["switches"] == resolve("clean-submission") and manifest["compliance"]["level"] == "review"
    assert manifest["scene"] == {"split": "test-dev", "seed": 1_000_003, "bank": 1, "ordinal": 3}
    assert manifest["model"] == {"name": "gpt-6-astra", "effort": "high"}
    assert manifest["costs"]["executions"] == 7 and manifest["costs"]["native_steps"] == 401
    assert manifest["results"]["score"] == 15.0 and manifest["process"]["delegations"] == 1
    assert manifest["harness_digest"] == harness_digest() and len(manifest["harness_digest"]) == 64
    assert "tool_calls.jsonl" in manifest["artifacts"]["files"] and manifest["artifacts"]["video"] is None


def test_manifest_is_append_only(tmp_path):
    run = synthetic_run(tmp_path / "run")
    switches = resolve("full")
    first = write_manifest(run, identity=IDENTITY, switches=switches, scene=SCENE)
    before = first.read_bytes()
    with pytest.raises(FileExistsError):
        write_manifest(run, identity=IDENTITY, switches=switches, scene=SCENE)
    second = write_manifest(run, identity=IDENTITY, switches=switches, scene=SCENE, results={"score": 100.0},
                            amend=True, notes="rescored")
    third = write_manifest(run, identity=IDENTITY, switches=switches, scene=SCENE, amend=True)
    assert [p.name for p in manifest_paths(run)] == ["manifest.json", "manifest-1.json", "manifest-2.json"]
    assert first.read_bytes() == before
    assert json.loads(second.read_text())["amendment"] == {"number": 1, "amends": "manifest.json"}
    assert json.loads(third.read_text())["amendment"] == {"number": 2, "amends": "manifest-1.json"}
    assert read_manifest(run)["amendment"]["number"] == 2


def test_manifest_validation(tmp_path):
    run = synthetic_run(tmp_path / "run")
    full = resolve("full")
    with pytest.raises(ManifestError, match="expanded"):
        write_manifest(run, identity=IDENTITY, switches={"budget.mode": "off"})
    with pytest.raises(ManifestError, match="phase"):
        write_manifest(run, identity={**IDENTITY, "phase": "playground"}, switches=full)
    with pytest.raises(ManifestError, match="run_id"):
        write_manifest(run, identity={**IDENTITY, "run_id": "../x"}, switches=full)
    with pytest.raises(ManifestError, match="split"):
        write_manifest(run, identity=IDENTITY, switches=full, scene={"split": "train", "seed": 1})
    with pytest.raises(ManifestError, match="bank"):
        write_manifest(run, identity=IDENTITY, switches=full, scene={"seed": 1_000_003, "bank": 2})
    with pytest.raises(ManifestError, match="amend"):
        write_manifest(run, identity=IDENTITY, switches=full, amend=True)
    assert not manifest_paths(run)


def test_digests(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x = 1\n")
    first = harness_digest(tmp_path)
    (tmp_path / "pkg" / "a.py").write_text("x = 2\n")
    assert harness_digest(tmp_path) != first
    (tmp_path / "notes.md").write_text("ignored")
    assert harness_digest(tmp_path) == harness_digest(tmp_path)
    assert tree_digest(tmp_path / "missing") is None and len(tree_digest(tmp_path)) == 64


def make_manifest(tmp_path, run_id, **identity):
    run = synthetic_run(tmp_path / run_id)
    profile = identity.pop("profile", "full")
    write_manifest(run, identity={**IDENTITY, "run_id": run_id, **identity}, switches=resolve("full"),
                   profile=profile, scene=SCENE)
    return run


def test_results_store_dedup_and_amendments(tmp_path):
    store = tmp_path / "results.jsonl"
    a, b = make_manifest(tmp_path, "a"), make_manifest(tmp_path, "b", task="push_T", phase="practice")
    assert results.append(store, [a, b]) == 2
    assert results.append(store, a) == 0 and results.append(store, read_manifest(b)) == 0
    write_manifest(a, identity={**IDENTITY, "run_id": "a"}, switches=resolve("full"), profile="full",
                   scene=SCENE, results={"score": 100.0}, amend=True)
    assert results.ingest(store, tmp_path) == 1
    assert results.ingest(store, tmp_path) == 0
    assert len(results.load(store, latest=False)) == 3
    latest = results.load(store)
    assert [results.run_id(r) for r in latest] == ["a", "b"] and latest[0]["results"]["score"] == 100.0


def test_results_query(tmp_path):
    store = tmp_path / "results.jsonl"
    for run_id, extra in {"a": {}, "b": {"task": "push_T"}, "c": {"phase": "practice"}}.items():
        results.append(store, make_manifest(tmp_path, run_id, **extra))
    records = results.load(store)
    assert [results.run_id(r) for r in results.query(records, task="push_T")] == ["b"]
    assert len(results.query(records, phase="test", split="test-dev", profile="full")) == 2
    assert len(results.query(records, task=["push_T", "stack_blocks"], phase=("test",))) == 2
    assert results.query(records, profile="clean-submission") == []
    assert results.tasks(records) == ["push_T", "stack_blocks"] and results.profiles(records) == ["full"]
    with pytest.raises(ValueError):
        results.append(store, {"identity": {"run_id": "x"}})
