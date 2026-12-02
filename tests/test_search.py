"""rag/search.py 및 tools/recipes.py 단위 테스트."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from core.schema import EXPIRY_SOON_DAYS
from rag import search
from tools import ingredients, recipes


def test_find_by_name_exact_compact_and_slug() -> None:
    exact = search.find_by_name("알리오 올리오")
    assert exact is not None
    assert exact["name"] == "알리오 올리오"

    compact = search.find_by_name("알리오올리오")
    assert compact is not None
    assert compact["name"] == "알리오 올리오"

    slug = search.find_by_name("aglio-olio")
    assert slug is not None
    assert slug["name"] == "알리오 올리오"

    assert search.find_by_name("존재하지않는요리") is None


def test_search_recipes_ranks_by_ingredient_overlap() -> None:
    results = search.search_recipes(["바나나", "계란"], top_k=3)
    assert len(results) >= 1
    assert results[0]["name"] == "바나나 팬케이크"
    assert results[0]["missing_ingredients"] == []


def test_search_recipes_prioritizes_short_expiry_ingredients() -> None:
    today = date.today()
    soon_expiry = (today + timedelta(days=1)).isoformat()
    later_expiry = (today + timedelta(days=14)).isoformat()

    # 두부(내일까지)와 파스타면(14일 남음)을 동시에 가졌을 때 마감임박 두부 레시피가 우선 추천되어야 함
    results = search.search_recipes(
        [
            {"name": "두부", "expiry": soon_expiry},
            {"name": "파스타면", "expiry": later_expiry},
        ],
        top_k=3,
        today=today,
    )
    assert len(results) >= 1
    assert "두부" in results[0]["matched_ingredients"]
    assert results[0]["urgent_ingredients"][0]["name"] == "두부"


def test_search_recipes_filters_by_korean_query() -> None:
    results = search.search_recipes(
        ["김치", "돼지고기", "두부", "바나나", "계란"],
        query="매운 거",
        top_k=3,
    )
    assert len(results) >= 1
    names = [r["name"] for r in results]
    assert "바나나 팬케이크" not in names
    assert any("김치" in n or "제육" in n or "순두부" in n for n in names)


def test_recommend_recipe_empty_fridge_returns_sad(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingredients, "load", lambda: [])

    res = recipes.recommend_recipe({})
    assert res.emotion == "sad"
    assert res.say is not None and "재료" in res.say


def test_recommend_recipe_no_matching_recipe_returns_sad(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingredients, "load", lambda: [{"name": "수박", "expiry": None}])

    res = recipes.recommend_recipe({})
    assert res.emotion == "sad"
    assert res.say is not None and "못 찾았어" in res.say


def test_recommend_recipe_prioritizes_soon_expiry_in_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    today = date.today()
    soon_day = (today + timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
    fresh_day = (today + timedelta(days=12)).isoformat()

    monkeypatch.setattr(
        ingredients,
        "load",
        lambda: [
            {"name": "두부", "expiry": soon_day},
            {"name": "김치", "expiry": fresh_day},
            {"name": "돼지고기", "expiry": fresh_day},
        ],
    )

    res = recipes.recommend_recipe({"query": "매운 거"})
    assert res.emotion == "curious"
    assert res.say is not None
    assert "소비기한이 임박한 두부" in res.say
    assert "추천할게" in res.say


def test_preferences_filter_disliked_and_boost_liked(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from rag.search import find_by_name
    from tools import ingredients, preferences, recipes

    monkeypatch.setattr(ingredients, "INGREDIENTS_PATH", tmp_path / "ingredients.json")
    monkeypatch.setattr(preferences, "PREFERENCES_PATH", tmp_path / "settings.json")

    res_dislike = preferences.set_preference({"dislike": "매운 음식"})
    assert res_dislike.emotion == "nod"
    assert "매운 음식" in res_dislike.say

    res_like = preferences.set_preference({"like": "단 음식"})
    assert res_like.emotion == "happy"
    assert "단 음식" in res_like.say

    today = date.today()
    ft_recipe = find_by_name("프렌치 토스트") or {}
    items = [
        {"name": "두부", "expiry": (today + timedelta(days=2)).isoformat()},
        {"name": "김치", "expiry": (today + timedelta(days=5)).isoformat()},
    ]
    for req in ft_recipe.get("ingredients", []):
        if req not in {"두부", "김치"}:
            items.append({"name": req, "expiry": (today + timedelta(days=4)).isoformat()})
    ingredients._save(items)

    rec = recipes.recommend_recipe({})
    assert rec.emotion == "curious"
    assert "매운 음식은 빼고" in rec.say
    assert "단 음식 취향 맞춰서" in rec.say
    assert "김치찌개" not in rec.say
    assert "마파두부" not in rec.say
    assert "프렌치토스트" in rec.say
