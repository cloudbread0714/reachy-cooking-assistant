import json
from datetime import date, timedelta

import pytest

from core.prompt import build_system_prompt
from rag.search import find_by_name
from tools import cooking, ingredients


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(cooking, "GENERATED_DIR", tmp_path)
    monkeypatch.setattr(ingredients, "INGREDIENTS_PATH", tmp_path / "ingredients.json")

    # 기본 요리 테스트용(계란말이) 필수 재료 사전 세팅
    gyeran = find_by_name("계란말이") or {}
    future = (date.today() + timedelta(days=5)).isoformat()
    ingredients._save([{"name": item, "expiry": future} for item in gyeran.get("ingredients", [])])

    cooking._reset()
    yield
    cooking._reset()


def test_recipe_from_data_then_next_prev_repeat():
    asked = cooking.start_cooking({"recipe": "계란말이", "steps": ["무시될 단계"]})
    assert "몇 인분" in asked.say and cooking.as_context() is None
    start = cooking.set_servings({"servings": 2})
    assert start.emotion == "excited" and "계란 네 개" in start.say
    assert cooking.as_context()["current_step"] == 1

    assert "대파를 잘게" in cooking.next_step({}).say
    assert "계란 네 개" in cooking.prev_step({}).say
    assert "지금이 첫 단계야" in cooking.prev_step({}).say
    assert "계란 네 개" in cooking.repeat_step({}).say


def test_finish_after_last_step():
    cooking.start_cooking({"recipe": "계란말이"})
    cooking.set_servings({"servings": 2})
    for _ in range(7):
        cooking.next_step({})
    assert "마지막" in cooking.repeat_step({}).say
    done = cooking.next_step({})
    assert "계란말이" in done.say and done.emotion == "happy"
    assert cooking.as_context() is None


def test_start_cooking_blocks_when_ingredients_missing():
    ingredients._save([{"name": "김치", "expiry": "2099-12-31"}])
    res = cooking.start_cooking({"recipe": "계란말이"})
    assert res.emotion == "shake"
    assert "없어서 계란말이는 만들 수 없어" in res.say
    assert cooking.as_context() is None


def test_start_cooking_blocks_when_ingredient_expired():
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    ingredients._save([{"name": "계란", "expiry": yesterday}])
    res = cooking.start_cooking({"recipe": "계란말이"})
    assert res.emotion == "shake"
    assert "없어서 계란말이는 만들 수 없어" in res.say
    assert cooking.as_context() is None


def test_start_cooking_blocks_llm_recipe_when_ingredients_missing():
    ingredients._save([{"name": "두부", "expiry": "2099-12-31"}])
    res = cooking.start_cooking(
        {"recipe": "연어 스테이크", "ingredients": ["연어"], "steps": ["연어를 구워줘."]}
    )
    assert res.emotion == "shake"
    assert "연어가 없어서 연어 스테이크는 만들 수 없어" in res.say
    assert cooking.as_context() is None


def test_llm_steps_saved_and_reused(tmp_path):
    ingredients._save([{"name": "감자", "expiry": "2099-12-31"}])
    cooking.start_cooking({"recipe": "감자수프", "steps": ["물 끓여줘.", "떡이랑 라면 넣어줘."]})
    saved = json.loads((tmp_path / "감자수프.json").read_text(encoding="utf-8"))
    assert saved["steps"] == ["물 끓여줘.", "떡이랑 라면 넣어줘."]

    cooking.start_cooking({"recipe": "감자수프", "steps": ["다른 순서"]})
    again = cooking.set_servings({"servings": 1})
    assert "물 끓여줘" in again.say  # 저장된 순서 그대로


def test_llm_recipe_without_ingredients_guesses_from_name():
    # LLM 이 ingredients 안 줘도 이름에서 주재료 추측해서 막음
    ingredients._save([{"name": "두부", "expiry": "2099-12-31"}])
    res = cooking.start_cooking({"recipe": "연어 스테이크", "steps": ["연어를 구워줘."]})
    assert res.emotion == "shake" and "연어" in res.say
    assert cooking.as_context() is None


def test_llm_recipe_with_no_guessable_ingredient_asks_first():
    # 이름에서도 재료를 못 찾으면 요리 시작 안 하고 재료를 물어봄
    ingredients._save([{"name": "두부", "expiry": "2099-12-31"}])
    res = cooking.start_cooking({"recipe": "아무거나볶음", "steps": ["볶아줘."]})
    assert res.emotion == "curious" and "재료" in res.say
    assert cooking.as_context() is None


def test_guess_required_from_name():
    assert cooking._guess_required("연어 스테이크") == ["연어"]


def test_missing_message_topic_particle():
    ingredients._save([])
    res = cooking.start_cooking({"recipe": "두부조림"})
    assert "두부조림은 만들 수 없어" in res.say


def test_unknown_recipe_without_steps():
    result = cooking.start_cooking({"recipe": "없는요리", "steps": None})
    assert result.emotion == "confused" and cooking.as_context() is None


def test_step_actions_when_not_cooking():
    for action in (cooking.next_step, cooking.prev_step, cooking.repeat_step, cooking.stop_cooking):
        assert action({}).say == cooking.NOT_COOKING.say


def test_prompt_has_state():
    cooking.start_cooking({"recipe": "계란말이"})
    cooking.set_servings({"servings": 2})
    prompt = build_system_prompt(
        {"today": "2026-11-30", "ingredients": [{"name": "우유", "expiry": None}], "cooking": cooking.as_context()}
    )
    assert "2026-11-30" in prompt and "우유" in prompt and "계란말이" in prompt and "confused" in prompt


def test_servings_scale_amounts():
    cooking.start_cooking({"recipe": "계란말이"})
    start = cooking.set_servings({"servings": 1})
    assert start.say.startswith("1인분으로 할게!") and "계란 두 개" in start.say


@pytest.mark.parametrize("text, n", [
    ("2인분", 2), ("두 명이서", 2), ("셋이서", 3), ("혼자 먹을 거야", 1), ("이인분", 2), ("네 명", 4), ("네", None),
])
def test_parse_servings(text, n):
    assert cooking.parse_servings(text) == n


def test_scale_step_words():
    assert cooking.scale_step("냄비에 물 세 컵을 끓여줘.", 2) == "냄비에 물 여섯 컵을 끓여줘."
    assert cooking.scale_step("물 세 컵", 0.5) == "물 한 컵 반"
    assert cooking.scale_step("익으면 한쪽부터 말아줘.", 2) == "익으면 한쪽부터 말아줘."  # 한쪽은 양 아님
