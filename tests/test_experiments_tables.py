import csv
import io
import json

import pytest

from knowin_agent.experiments import make_tables as mt
from knowin_agent.experiments import results
from knowin_agent.experiments.manifest import SCHEMA
from knowin_agent.experiments.switches import resolve
from knowin_agent.knowledge import task_dimension


def record(run_id, *, profile="full", task="stack_blocks", phase="test", split="test-dev", score=0.0, success=False,
           pipeline=None, round=None, executions=10, tokens="unknown", excluded=False, steps=300):
    return {
        "schema": SCHEMA, "profile": profile, "switches": resolve(profile),
        "identity": {"run_id": run_id, "task": task, "phase": phase, "parent_run": None, "pipeline_id": pipeline,
                     "round": round},
        "scene": {"split": split, "seed": 1_000_000, "bank": 1, "ordinal": 0},
        "results": {"score": score, "success": success, "excluded": excluded},
        "costs": {"native_steps": steps, "native_step_limit": 600, "executions": executions,
                  "decisions": {"total": 20}, "tokens": tokens, "wall_seconds": 100.0},
        "process": {"tool_calls": {"total": 8}, "delegations": 1, "async_tracks": 2, "stalls": 0,
                    "over_budget_refusals": 1},
    }


@pytest.fixture
def records():
    # stack_blocks: Generalization, insert_tubes: Precision, insert_key: Precision
    assert task_dimension("stack_blocks") == "Generalization"
    assert task_dimension("insert_tubes") == task_dimension("insert_key") == "Precision"
    return [
        record("f1", task="stack_blocks", score=100.0, success=True),
        record("f2", task="stack_blocks", score=15.0),
        record("f3", task="insert_tubes", score=50.0, tokens={"input": 1000, "cached": 0, "output": 100}),
        record("f4", task="insert_key", score=0.0),
        record("fx", task="insert_key", score=100.0, success=True, excluded=True),
        record("fp", task="insert_key", phase="practice", split="explore", score=100.0),
        record("n1", profile="ablate-no-review", task="stack_blocks", score=15.0),
        record("n2", profile="ablate-no-review", task="insert_tubes", score=100.0, success=True),
        record("n3", profile="ablate-no-review", task="fold_clothes", score=40.0),
    ]


def rows(table):
    return {tuple(r[:table.key_columns]): dict(zip(table.columns, r)) for r in table.rows}


def test_main_table(records):
    table = mt.main_table(records)
    by = rows(table)
    assert by[("full", "task", "stack_blocks")]["mean_score"] == pytest.approx(57.5)
    assert by[("full", "task", "stack_blocks")]["success_rate"] == 0.5
    assert by[("full", "task", "insert_key")]["n"] == 1, "excluded run dropped"
    precision = by[("full", "dimension", "Precision")]
    assert precision["mean_score"] == pytest.approx(25.0) and precision["tasks"] == 2 and precision["n"] == 2
    overall = by[("full", "overall", "all")]
    assert overall["mean_score"] == pytest.approx((57.5 + 50 + 0) / 3) and overall["tasks"] == 3
    assert table.cells["full|task|stack_blocks|mean_score"] == ["f1", "f2"]
    assert table.cells["full|dimension|Precision|n"] == ["f3", "f4"]
    assert table.cells["full|overall|all|success_rate"] == ["f1", "f2", "f3", "f4"]
    assert table.cells["full|dropped"] == ["fx"]
    assert all("fp" not in ids for ids in table.cells.values()), "practice runs never enter the main table"


def test_ablation_uses_common_tasks(records):
    table = mt.ablation_table(records, baseline="full")
    by = rows(table)
    overall = by[("ablate-no-review", "all")]
    assert overall["tasks"] == 2, "fold_clothes has no baseline and insert_key no ablation run"
    assert overall["baseline_score"] == pytest.approx((57.5 + 50) / 2)
    assert overall["score"] == pytest.approx((15 + 100) / 2)
    assert overall["delta_score"] == pytest.approx(overall["score"] - overall["baseline_score"])
    assert overall["delta_sr"] == pytest.approx(0.5 - 0.25)
    assert overall["switch_diff"] == "evolution.review_merge: True→False"
    assert table.cells["ablate-no-review|all|baseline_score"] == ["f1", "f2", "f3"]
    assert table.cells["ablate-no-review|all|score"] == ["n1", "n2"]
    assert table.cells["ablate-no-review|all|delta_score"] == ["f1", "f2", "f3", "n1", "n2"]
    assert by[("ablate-no-review", "insert_tubes")]["delta_score"] == pytest.approx(50.0)
    assert mt.ablation_table(records, baseline="absent").rows == []


def test_cost_table(records):
    table = mt.cost_table(records)
    by = rows(table)
    full = by[("full", "test")]
    assert full["n"] == 5 and full["native_steps"] == 300 and full["step_usage_rate"] == pytest.approx(0.5)
    assert full["input_tokens"] == 1000 and table.cells["full|test|input_tokens"] == ["f3"]
    assert full["over_budget_refusals"] == 1 and full["tool_calls"] == 8 and full["decisions"] == 20
    assert ("full", "practice") in by


def test_learning_curve():
    records = [
        record("p1", phase="practice", split="explore", pipeline="pipe", round=1, executions=20),
        record("p2", phase="practice", split="explore", pipeline="pipe", round=1, executions=20),
        record("p3", phase="practice", split="explore", pipeline="pipe", round=2, executions=30),
        record("t1", pipeline="pipe", round=1, score=15.0),
        record("t2", pipeline="pipe", round=1, score=45.0),
        record("t3", pipeline="pipe", round=2, score=100.0, success=True),
        record("t4", score=100.0),
    ]
    table = mt.learning_curve(records)
    points = [(r[3], r[4], r[5]) for r in table.rows]
    assert points == [(1, 40, 30.0), (2, 70, 100.0)]
    assert table.cells["full|stack_blocks|pipe|2|cumulative_practice_executions"] == ["p1", "p2", "p3"]
    assert table.cells["full|stack_blocks|pipe|1|test_dev_mean_score"] == ["t1", "t2"]


def test_write_tables_from_store(tmp_path, records):
    store = tmp_path / "results.jsonl"
    results.append(store, records)
    written = mt.write_tables(store, tmp_path / "tables")
    for name in ("main", "ablation", "cost", "learning_curve"):
        for suffix in ("md", "csv", "cells.json"):
            assert written[f"{name}.{suffix}"].is_file()
    main_csv = list(csv.DictReader(io.StringIO(written["main.csv"].read_text())))
    assert {"profile", "level", "name", "mean_score", "success_rate", "n"} <= set(main_csv[0])
    sidecar = json.loads(written["main.cells.json"].read_text())
    assert sidecar["filters"]["split"] == "test-dev" and sidecar["cells"]["full|task|stack_blocks|n"] == ["f1", "f2"]
    markdown = written["main.md"].read_text()
    assert "| full | task | stack_blocks | Generalization | 1 | 57.5 | 50.0% | 2 |" in markdown
    assert "| ablate-no-review | insert_tubes |  | 1 | 50.0 | 100.0 | +50.0 | 0.0% | 100.0% | +100.0% | 1 | 1 |" in \
        written["ablation.md"].read_text()
    assert (tmp_path / "tables" / "tables.md").read_text().count("### ") == 4


def test_cli(tmp_path, records):
    store = tmp_path / "results.jsonl"
    results.append(store, records)
    assert mt.main(["--results", str(store), "--out", str(tmp_path / "out"), "--split", "any"]) == 0
    sidecar = json.loads((tmp_path / "out" / "main.cells.json").read_text())
    assert sidecar["filters"]["split"] is None
