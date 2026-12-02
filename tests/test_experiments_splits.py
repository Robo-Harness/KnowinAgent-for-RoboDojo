import json

import pytest

from knowin_agent.backends.robodojo.layouts import LAYOUT_SUBDIR
from knowin_agent.experiments import splits as sp
from knowin_agent.experiments.splits import (EXPLORE, TEST_DEV, VALIDATE, SplitViolation, assert_not_test_dev, build_splits,
                                     check_splits, load_splits, save_splits, scenes_for, selection_scenes, split_of)


def fake_root(tmp_path, sizes):
    root = tmp_path / "RoboDojo"
    for task, counts in sizes.items():
        for bank, count in enumerate(counts):
            directory = root / LAYOUT_SUBDIR / str(bank)
            directory.mkdir(parents=True, exist_ok=True)
            for n in range(count):
                (directory / f"{task}_{n}.json").write_text("{}")
    return root


def test_disjoint_and_bank_rule():
    data = build_splits(["stack_blocks", "push_T"], bank_sizes=(20, 10, 10))
    for task, splits in data["tasks"].items():
        sets = {name: set(seeds) for name, seeds in splits.items()}
        assert len(sets[EXPLORE]) == 6 and len(sets[VALIDATE]) == 3 and len(sets[TEST_DEV]) == 3
        assert not (sets[EXPLORE] & sets[VALIDATE]) and not (sets[TEST_DEV] & (sets[EXPLORE] | sets[VALIDATE]))
        assert all(s < 1_000_000 for s in sets[EXPLORE] | sets[VALIDATE])
        assert all(s >= 1_000_000 for s in sets[TEST_DEV])
        assert {s // 1_000_000 for s in sets[TEST_DEV]} == {1, 2}, "test-dev interleaves banks 1 and 2"


def test_deterministic_and_independent_of_task_set():
    a = build_splits(["stack_blocks", "push_T"], bank_sizes=(20, 10, 10))
    b = build_splits(["push_T", "stack_blocks"], bank_sizes=(20, 10, 10))
    c = build_splits(["stack_blocks"], bank_sizes=(20, 10, 10))
    assert a == b and a["tasks"]["stack_blocks"] == c["tasks"]["stack_blocks"]
    other = build_splits(["stack_blocks"], bank_sizes=(20, 10, 10), rng_seed=7)
    assert other["tasks"] != c["tasks"]


def test_root_matches_explicit_counts(tmp_path):
    root = fake_root(tmp_path, {"stack_blocks": (12, 4, 3), "stack_blocks_random": (10, 2, 2)})
    from_root = build_splits(root=root, counts={EXPLORE: 4, VALIDATE: 2, TEST_DEV: 3})
    assert sorted(from_root["tasks"]) == ["stack_blocks", "stack_blocks_random"]
    explicit = build_splits(bank_sizes={"stack_blocks": (12, 4, 3), "stack_blocks_random": (10, 2, 2)},
                            counts={EXPLORE: 4, VALIDATE: 2, TEST_DEV: 3})
    assert from_root["tasks"] == explicit["tasks"]
    assert from_root["bank_sizes"]["stack_blocks"] == [12, 4, 3]


def test_not_enough_layouts():
    with pytest.raises(ValueError, match="bank 0"):
        build_splits(["stack_blocks"], bank_sizes=(5, 10, 10))
    with pytest.raises(ValueError, match="banks 1-2"):
        build_splits(["stack_blocks"], bank_sizes=(20, 1, 1))
    with pytest.raises(ValueError):
        build_splits(["stack_blocks"])


def test_defaults_to_all_tasks():
    assert len(build_splits(bank_sizes=(20, 10, 10))["tasks"]) == 42


def test_check_splits_rejects_overlap_and_wrong_bank():
    data = build_splits(["stack_blocks"], bank_sizes=(20, 10, 10))
    overlap = json.loads(json.dumps(data))
    overlap["tasks"]["stack_blocks"][VALIDATE].append(overlap["tasks"]["stack_blocks"][EXPLORE][0])
    with pytest.raises(SplitViolation, match="both"):
        check_splits(overlap)
    wrong = json.loads(json.dumps(data))
    wrong["tasks"]["stack_blocks"][EXPLORE].append(1_000_009)
    with pytest.raises(SplitViolation, match="bank"):
        check_splits(wrong)
    leaked = json.loads(json.dumps(data))
    leaked["tasks"]["stack_blocks"][TEST_DEV].append(19)
    with pytest.raises(SplitViolation):
        check_splits(leaked)


def test_guards(tmp_path, monkeypatch):
    data = build_splits(["stack_blocks"], bank_sizes=(20, 10, 10))
    path = save_splits(data, tmp_path / "splits.json")
    monkeypatch.setenv(sp.SPLITS_ENV, str(path))
    test_dev = scenes_for(TEST_DEV, "stack_blocks")
    validate = scenes_for(VALIDATE, "stack_blocks")
    assert split_of(test_dev[0], "stack_blocks") == TEST_DEV and split_of(validate[0], "stack_blocks") == VALIDATE
    for seed in test_dev:
        with pytest.raises(SplitViolation, match="test-dev"):
            assert_not_test_dev(seed, "stack_blocks")
    unused_bank1 = next(s for s in range(1_000_000, 1_000_010) if s not in test_dev)
    with pytest.raises(SplitViolation, match="bank 1"):
        assert_not_test_dev(unused_bank1, "stack_blocks")
    for seed in validate + scenes_for(EXPLORE, "stack_blocks"):
        assert_not_test_dev(seed, "stack_blocks")
    assert selection_scenes("stack_blocks") == validate
    with pytest.raises(SplitViolation):
        selection_scenes("stack_blocks", split=TEST_DEV)
    with pytest.raises(SplitViolation, match="no splits"):
        scenes_for(EXPLORE, "push_T")
    with pytest.raises(ValueError):
        scenes_for("official", "stack_blocks")


def test_missing_splits_file_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv(sp.SPLITS_ENV, str(tmp_path / "absent.json"))
    with pytest.raises(SplitViolation, match="not found"):
        assert_not_test_dev(3, "stack_blocks")


def test_load_checks_tampered_file(tmp_path):
    data = build_splits(["stack_blocks"], bank_sizes=(20, 10, 10))
    data["tasks"]["stack_blocks"][EXPLORE].append(data["tasks"]["stack_blocks"][TEST_DEV][0])
    path = tmp_path / "splits.json"
    path.write_text(json.dumps(data))
    with pytest.raises(SplitViolation):
        load_splits(path)


def test_cli(tmp_path):
    out = tmp_path / "splits.json"
    assert sp.main(["--bank-sizes", "20,10,10", "--tasks", "stack_blocks,push_T", "--explore", "4",
                    "--out", str(out)]) == 0
    data = load_splits(out)
    assert data["counts"][EXPLORE] == 4 and sorted(data["tasks"]) == ["push_T", "stack_blocks"]
