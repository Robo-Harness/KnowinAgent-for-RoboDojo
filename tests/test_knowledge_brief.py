import re

import pytest

from knowin_agent.knowledge import DIMENSIONS, base_task, knowledge_switches, task_brief, task_dimension, task_names
from knowin_agent.knowledge import brief as module
from knowin_agent.knowledge.tasks import assets

ALL_ON = {"knowledge.scoring": "code", "knowledge.recipe": True, "knowledge.task_source": True,
          "knowledge.object_models": True}


def test_default_brief_order_and_parts():
    brief = task_brief("stack_blocks")
    assert brief.parts == ("scoring/_common.md", "scoring/stack_blocks.md", "recipe/stack_blocks.md",
                           "reference/code/stack_blocks.md")
    text = brief.text
    order = [text.index(h) for h in (module.SCORING_HEADING, module.RECIPE_HEADING, module.SOURCE_HEADING)]
    assert order == sorted(order)
    assert module.OBJECTS_HEADING not in text
    assert module.RECIPE_RULE in text
    assert str(brief) == text
    assert set(brief.digests) == set(brief.parts) and not brief.missing


def test_scoring_levels_gate_notes_and_source():
    off = task_brief("stack_blocks", {"knowledge.scoring": "off", "knowledge.recipe": False,
                                      "knowledge.task_source": False})
    assert off.text == "" and off.parts == ()
    docs = task_brief("stack_blocks", {"knowledge.scoring": "docs", "knowledge.recipe": False,
                                       "knowledge.task_source": False})
    assert docs.parts == ("scoring/_common.md", "scoring/stack_blocks.md")
    code = task_brief("stack_blocks", {"knowledge.scoring": "code", "knowledge.recipe": False,
                                       "knowledge.task_source": False})
    assert code.parts == docs.parts + ("reference/code/stack_blocks.md",)
    assert code.text.startswith(docs.text)


def test_task_source_included_once_and_after_recipe_unless_scoring_code():
    both = task_brief("stack_blocks", {"knowledge.scoring": "code", "knowledge.task_source": True})
    assert both.text.count(module.SOURCE_HEADING) == 1
    assert both.text.index(module.SOURCE_HEADING) < both.text.index(module.RECIPE_HEADING)
    docs = task_brief("stack_blocks", {"knowledge.scoring": "docs", "knowledge.task_source": True})
    assert docs.text.index(module.RECIPE_HEADING) < docs.text.index(module.SOURCE_HEADING)


def test_object_models_only_when_switched_on_and_last():
    brief = task_brief("stack_blocks", ALL_ON)
    assert brief.parts[-1] == "reference/objects/stack_blocks.md"
    assert brief.text.index(module.OBJECTS_HEADING) > brief.text.index(module.SOURCE_HEADING)


def test_recipe_rule_needs_scoring():
    brief = task_brief("stack_blocks", {"knowledge.scoring": "off", "knowledge.task_source": False})
    assert brief.parts == ("recipe/stack_blocks.md",)
    assert module.RECIPE_RULE not in brief.text and module.RECIPE_TOOLS in brief.text


def test_random_variant_uses_base_task_files():
    plain, random = task_brief("stack_blocks", ALL_ON), task_brief("stack_blocks_random", ALL_ON)
    assert random.parts == plain.parts and random.text == plain.text
    assert random.task == "stack_blocks_random"
    assert base_task("push_T_random") == "push_T"


def test_nested_switches_and_on_off_strings():
    flat = knowledge_switches({"knowledge.recipe": "off"})
    nested = knowledge_switches({"knowledge": {"recipe": False}, "agent.model": "ignored"})
    assert flat == nested and flat["knowledge.recipe"] is False


@pytest.mark.parametrize("bad", [{"knowledge.scoring": "full"}, {"knowledge.recipe": "yes"},
                                 {"knowledge.unknown": True}])
def test_bad_switches_raise(bad):
    with pytest.raises(ValueError):
        task_brief("stack_blocks", bad)


def test_invalid_task_name_and_unknown_task():
    with pytest.raises(ValueError):
        task_brief("../etc/passwd")
    brief = task_brief("no_such_task", ALL_ON)
    assert brief.parts == ("scoring/_common.md",)
    assert "scoring/no_such_task.md" in brief.missing and "recipe/no_such_task.md" in brief.missing


def test_manifest_entry():
    entry = task_brief("insert_tubes").manifest()
    assert entry["parts"] and len(entry["sha256"]) == 64 and entry["switches"]["knowledge.object_models"] is False


def test_every_task_composes_with_all_parts():
    names = task_names()
    assert len(names) == 42
    for name in names:
        brief = task_brief(name, ALL_ON)
        assert not brief.missing, name
        assert task_dimension(name) in DIMENSIONS


def test_checksum_mismatch_is_refused(monkeypatch):
    original = module._manifest

    def tampered(directory):
        pins = dict(original(directory))
        if directory == "recipe":
            pins["stack_blocks.md"] = "0" * 64
        return pins

    monkeypatch.setattr(module, "_manifest", tampered)
    with pytest.raises(ValueError, match="checksum"):
        task_brief("stack_blocks")


def test_assets_have_no_legacy_wording():
    old = "e" + "vo"  # assembled so repo-wide greps for the legacy name stay clean
    banned = re.compile(rf"scripts/env\.py|embodied{old}|\b{old}\b|submission", re.IGNORECASE)
    for directory in ("recipe", "reference", "scoring"):
        for path in assets().joinpath(directory).iterdir():
            if path.is_file() and path.name != "LICENSE":
                assert not banned.search(path.read_text(encoding="utf-8")), path.name
        for sub in ("code", "objects"):
            folder = assets().joinpath(directory, sub)
            if folder.is_dir():
                for path in folder.iterdir():
                    assert not banned.search(path.read_text(encoding="utf-8")), path.name
