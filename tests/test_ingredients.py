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

    assert temp_ingredients_file.read_text(encoding="utf-8") == broken_content


def test_add_ingredient_without_expiry_asks_question(temp_ingredients_file: Path) -> None:
    res = ingredients.add_ingredient({"name": "두부", "expiry": None})

    assert res.say is not None and "소비기한은 언제까지야?" in res.say
    assert res.emotion == "curious"
    assert ingredients.load() == [{"name": "두부", "expiry": None}]


def test_add_ingredient_fills_unset_expiry_then_prioritizes_duplicates(
    temp_ingredients_file: Path,
) -> None:
    today = date.today()
    later = (today + timedelta(days=10)).isoformat()
    earlier = (today + timedelta(days=5)).isoformat()

    # 1) 기한 없이 먼저 등록 후 소비기한 입력 시 기존 미등록 항목 보완
    ingredients.add_ingredient({"name": "우유", "expiry": None})
    fill_res = ingredients.add_ingredient({"name": "우유", "expiry": later})
    assert fill_res.emotion == "nod"
    assert ingredients.load() == [{"name": "우유", "expiry": later}]

    # 2) 이미 소비기한이 있는 우유를 새로 사오면 덮어쓰지 않고 소비기한 짧은 순(1순위) 배치
    dup_res = ingredients.add_ingredient({"name": "우유", "expiry": earlier})
    assert dup_res.emotion == "curious"
    assert dup_res.say is not None and "1순위로 먼저 써야 해" in dup_res.say
    assert ingredients.load() == [
        {"name": "우유", "expiry": earlier},
        {"name": "우유", "expiry": later},
    ]


def test_remove_ingredient_consumes_shortest_expiry_first(temp_ingredients_file: Path) -> None:
    today = date.today()
    earlier = (today + timedelta(days=4)).isoformat()
    later = (today + timedelta(days=9)).isoformat()

    ingredients.add_ingredient({"name": "우유", "expiry": later})
    ingredients.add_ingredient({"name": "우유", "expiry": earlier})

    res = ingredients.remove_ingredient({"name": "우유"})
    assert res.emotion == "nod"
    assert res.say is not None
    assert earlier in res.say and later in res.say
    assert ingredients.load() == [{"name": "우유", "expiry": later}]


def test_add_ingredient_rejects_invalid_date(temp_ingredients_file: Path) -> None:
    res = ingredients.add_ingredient({"name": "계란", "expiry": "내일까지"})

    assert res.emotion == "confused"
    assert ingredients.load() == []


def test_list_ingredients_auto_alerts_soon_expiry(temp_ingredients_file: Path) -> None:
    empty_res = ingredients.list_ingredients({})
    assert empty_res.emotion == "sad"

    today = date.today()
    soon_day = (today + timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
    fresh_day = (today + timedelta(days=10)).isoformat()

    ingredients.add_ingredient({"name": "김치", "expiry": fresh_day})
    ingredients.add_ingredient({"name": "두부", "expiry": soon_day})

    list_res = ingredients.list_ingredients({})
    assert list_res.emotion == "curious"
    assert list_res.say is not None
    assert list_res.say.index("두부") < list_res.say.index("김치")
    assert "두부는" in list_res.say and "먼저 써줘" in list_res.say


def test_check_expiry_and_auto_alert_levels(temp_ingredients_file: Path) -> None:
    today = date.today()
    expired_day = (today - timedelta(days=2)).isoformat()
    soon_day = (today + timedelta(days=EXPIRY_SOON_DAYS)).isoformat()
    fresh_day = (today + timedelta(days=EXPIRY_SOON_DAYS + 5)).isoformat()

    # 1) 모두 여유 -> 자동 알림 없음(None), check_expiry는 happy
    ingredients.add_ingredient({"name": "당근", "expiry": fresh_day})
    assert ingredients.get_expiry_alert() is None
    assert ingredients.check_expiry({}).emotion == "happy"

    # 2) 3일 이내 임박 -> 자동 알림 curious
    ingredients.add_ingredient({"name": "두부", "expiry": soon_day})
    soon_alert = ingredients.get_expiry_alert()
    assert soon_alert is not None and soon_alert.emotion == "curious"
    assert soon_alert.say is not None and "두부" in soon_alert.say

    # 3) 소비기한 경과 -> 자동 알림 shake 우선
    ingredients.add_ingredient({"name": "우유", "expiry": expired_day})
    expired_alert = ingredients.get_expiry_alert()
    assert expired_alert is not None and expired_alert.emotion == "shake"
    assert expired_alert.say is not None and "우유" in expired_alert.say
