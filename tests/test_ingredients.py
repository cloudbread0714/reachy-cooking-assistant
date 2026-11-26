"""tools/ingredients.py 단위 테스트."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from core.schema import EXPIRY_SOON_DAYS
from tools import ingredients


@pytest.fixture
def temp_ingredients_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    target = tmp_path / "ingredients.json"
    monkeypatch.setattr(ingredients, "INGREDIENTS_PATH", target)
    return target


def test_load_returns_empty_when_file_missing(temp_ingredients_file: Path) -> None:
    assert not temp_ingredients_file.exists()
    assert ingredients.load() == []


def test_load_raises_and_preserves_corrupted_file(temp_ingredients_file: Path) -> None:
    broken_content = '{"broken": [1, 2,'
    temp_ingredients_file.write_text(broken_content, encoding="utf-8")

    with pytest.raises(ValueError):
        ingredients.load()

    # 파일이 빈 목록으로 덮어써지지 않고 원본 그대로 남아 있어야 함
    assert temp_ingredients_file.read_text(encoding="utf-8") == broken_content


def test_add_ingredient_without_expiry_asks_question(temp_ingredients_file: Path) -> None:
    res = ingredients.add_ingredient({"name": "두부", "expiry": None})

    assert res.say is not None and "유통기한은 언제까지야?" in res.say
    assert res.emotion == "curious"
    assert ingredients.load() == [{"name": "두부", "expiry": None}]


def test_add_ingredient_updates_existing_expiry(temp_ingredients_file: Path) -> None:
    ingredients.add_ingredient({"name": "우유", "expiry": None})
    res = ingredients.add_ingredient({"name": "우유", "expiry": "2026-12-01"})

    assert res.emotion == "nod"
    assert res.say is not None and "2026-12-01" in res.say
    assert ingredients.load() == [{"name": "우유", "expiry": "2026-12-01"}]


def test_add_ingredient_rejects_invalid_date(temp_ingredients_file: Path) -> None:
    res = ingredients.add_ingredient({"name": "계란", "expiry": "내일까지"})

    assert res.emotion == "confused"
    assert ingredients.load() == []


def test_remove_ingredient_existing_and_missing(temp_ingredients_file: Path) -> None:
    ingredients.add_ingredient({"name": "김치", "expiry": None})

    ok_res = ingredients.remove_ingredient({"name": "김치"})
    assert ok_res.emotion == "nod"
    assert ingredients.load() == []

    missing_res = ingredients.remove_ingredient({"name": "김치"})
    assert missing_res.emotion == "confused"


def test_list_ingredients_empty_and_populated(temp_ingredients_file: Path) -> None:
    empty_res = ingredients.list_ingredients({})
    assert empty_res.emotion == "sad"
    assert empty_res.say is not None and "없어" in empty_res.say

    ingredients.add_ingredient({"name": "우유", "expiry": "2026-12-05"})
    ingredients.add_ingredient({"name": "김치", "expiry": None})

    list_res = ingredients.list_ingredients({})
    assert list_res.emotion == "nod"
    assert list_res.say is not None
    assert "우유(2026-12-05까지)" in list_res.say
    assert "김치" in list_res.say


def test_check_expiry_expired_soon_and_fresh(temp_ingredients_file: Path) -> None:
    today = date.today()
    expired_day = (today - timedelta(days=2)).isoformat()
    soon_day = (today + timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
    fresh_day = (today + timedelta(days=EXPIRY_SOON_DAYS + 5)).isoformat()

    # 1) 모두 여유 있는 경우 -> happy
    ingredients.add_ingredient({"name": "당근", "expiry": fresh_day})
    fresh_res = ingredients.check_expiry({})
    assert fresh_res.emotion == "happy"

    # 2) 임박 재료 추가 -> curious
    ingredients.add_ingredient({"name": "두부", "expiry": soon_day})
    soon_res = ingredients.check_expiry({})
    assert soon_res.emotion == "curious"
    assert soon_res.say is not None and "두부" in soon_res.say

    # 3) 유통기한 지난 재료 추가 -> shake 우선
    ingredients.add_ingredient({"name": "우유", "expiry": expired_day})
    expired_res = ingredients.check_expiry({})
    assert expired_res.emotion == "shake"
    assert expired_res.say is not None and "우유" in expired_res.say and "두부" in expired_res.say
