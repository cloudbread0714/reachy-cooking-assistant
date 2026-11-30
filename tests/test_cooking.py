import json

import pytest

from core.prompt import build_system_prompt
from tools import cooking


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(cooking, "GENERATED_DIR", tmp_path)
    cooking._reset()
    yield
    cooking._reset()


def test_recipe_from_data_then_next_prev_repeat():
    start = cooking.start_cooking({"recipe": "계란말이", "steps": ["무시될 단계"]})
    assert start.emotion == "excited" and "계란 네 개" in start.say
    assert cooking.as_context()["current_step"] == 1

    assert "대파를 잘게" in cooking.next_step({}).say
    assert "계란 네 개" in cooking.prev_step({}).say
    assert "지금이 첫 단계야" in cooking.prev_step({}).say
    assert "계란 네 개" in cooking.repeat_step({}).say


def test_finish_after_last_step():
    cooking.start_cooking({"recipe": "계란말이"})
    for _ in range(7):
        cooking.next_step({})
    assert "마지막" in cooking.repeat_step({}).say
    done = cooking.next_step({})
    assert "계란말이" in done.say and done.emotion == "happy"
    assert cooking.as_context() is None


def test_llm_steps_saved_and_reused(tmp_path):
    cooking.start_cooking({"recipe": "감자수프", "steps": ["물 끓여줘.", "떡이랑 라면 넣어줘."]})
    saved = json.loads((tmp_path / "감자수프.json").read_text(encoding="utf-8"))
    assert saved["steps"] == ["물 끓여줘.", "떡이랑 라면 넣어줘."]

    again = cooking.start_cooking({"recipe": "감자수프", "steps": ["다른 순서"]})
    assert "물 끓여줘" in again.say  # 저장된 순서 그대로


def test_unknown_recipe_without_steps():
    result = cooking.start_cooking({"recipe": "없는요리", "steps": None})
    assert result.emotion == "confused" and cooking.as_context() is None


def test_step_actions_when_not_cooking():
    for action in (cooking.next_step, cooking.prev_step, cooking.repeat_step, cooking.stop_cooking):
        assert action({}).say == cooking.NOT_COOKING.say


def test_prompt_has_state():
    cooking.start_cooking({"recipe": "계란말이"})
    prompt = build_system_prompt(
        {"today": "2026-11-30", "ingredients": [{"name": "우유", "expiry": None}], "cooking": cooking.as_context()}
    )
    assert "2026-11-30" in prompt and "우유" in prompt and "계란말이" in prompt and "confused" in prompt
