"""재료 관리. (담당: 김민석)"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from core.schema import EXPIRY_SOON_DAYS, ToolResult

try:
    from vision.names import normalize_ingredient
except ImportError:  # 단위 테스트 격리 환경 대비
    def normalize_ingredient(name: str) -> str:  # type: ignore[misc]
        return name.strip()


INGREDIENTS_PATH = Path(__file__).resolve().parent.parent / "data" / "ingredients.json"


def _parse_iso_date(raw: Any) -> date | None:
    """'YYYY-MM-DD' 문자열을 date로 변환한다. 비어 있으면 None, 형식이 틀리면 ValueError."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"잘못된 날짜 타입: {raw!r}")
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) != 10:
        raise ValueError(f"잘못된 날짜 형식: {raw!r}")
    return date.fromisoformat(cleaned)


def _validate_item(item: Any) -> dict[str, str | None]:
    """단일 재료 항목의 스키마를 검증하고 정규화한다."""
    if not isinstance(item, dict):
        raise ValueError("ingredients.json 항목은 객체여야 합니다.")

    raw_name = item.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ValueError("ingredients.json 항목의 name이 비어 있습니다.")

    raw_expiry = item.get("expiry")
    parsed_date = _parse_iso_date(raw_expiry)
    expiry_str = parsed_date.isoformat() if parsed_date is not None else None

    return {
        "name": normalize_ingredient(raw_name),
        "expiry": expiry_str,
    }


def load() -> list[dict[str, str | None]]:
    """data/ingredients.json 을 읽어 검증된 재료 목록을 반환한다.

    파일이 없으면 빈 리스트를 반환하며, 파일이 손상된 경우 빈 목록으로 덮어쓰지 않고
    예외(ValueError)를 발생시킨다.
    """
    if not INGREDIENTS_PATH.exists():
        return []

    try:
        raw_text = INGREDIENTS_PATH.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"ingredients.json 읽기 실패: {error}") from error

    if not isinstance(data, list):
        raise ValueError("ingredients.json 최상위는 리스트여야 합니다.")

    return [_validate_item(item) for item in data]


def _save(items: list[dict[str, str | None]]) -> None:
    """재료 목록을 원자적으로 data/ingredients.json 에 저장한다."""
    INGREDIENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(items, ensure_ascii=False, indent=2) + "\n"

    fd, tmp_path = tempfile.mkstemp(
        dir=str(INGREDIENTS_PATH.parent),
        prefix=".ingredients_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(serialized)
        os.replace(tmp_path, INGREDIENTS_PATH)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def add_ingredient(params: dict) -> ToolResult:
    """재료를 추가하거나 기존 재료의 유통기한을 업데이트한다."""
    raw_name = params.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return ToolResult(say="어떤 재료를 추가할지 말해줄래?", emotion="confused")

    name = normalize_ingredient(raw_name)

    try:
        parsed_expiry = _parse_iso_date(params.get("expiry"))
    except ValueError:
        return ToolResult(
            say=f"{name} 유통기한 형식이 맞지 않아. YYYY-MM-DD 형태로 다시 알려줄래?",
            emotion="confused",
        )

    expiry_str = parsed_expiry.isoformat() if parsed_expiry is not None else None
    items = load()

    updated = False
    for item in items:
        if item["name"] == name:
            item["expiry"] = expiry_str
            updated = True
            break

    if not updated:
        items.append({"name": name, "expiry": expiry_str})

    _save(items)

    if expiry_str is None:
        return ToolResult(
            say=f"{name} 추가했어. 유통기한은 언제까지야?",
            emotion="curious",
        )

    if updated:
        return ToolResult(
            say=f"{name} 유통기한을 {expiry_str}까지로 바꿨어.",
            emotion="nod",
        )

    return ToolResult(
        say=f"{name} 추가했어. 유통기한은 {expiry_str}까지야.",
        emotion="nod",
    )


def remove_ingredient(params: dict) -> ToolResult:
    """냉장고 목록에서 지정한 재료를 제거한다."""
    raw_name = params.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return ToolResult(say="어떤 재료를 뺄지 말해줄래?", emotion="confused")

    name = normalize_ingredient(raw_name)
    items = load()
    remaining = [item for item in items if item["name"] != name]

    if len(remaining) == len(items):
        return ToolResult(
            say=f"냉장고에 {name}는 없어.",
            emotion="confused",
        )

    _save(remaining)
    return ToolResult(
        say=f"{name} 목록에서 뺐어.",
        emotion="nod",
    )


def list_ingredients(params: dict) -> ToolResult:
    """저장된 냉장고 재료 목록을 음성 안내 문장으로 반환한다."""
    _ = params
    items = load()
    if not items:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어.",
            emotion="sad",
        )

    formatted: list[str] = []
    for item in items:
        expiry = item.get("expiry")
        if expiry:
            formatted.append(f"{item['name']}({expiry}까지)")
        else:
            formatted.append(item["name"])

    joined = ", ".join(formatted)
    return ToolResult(
        say=f"냉장고에 {joined} 있어.",
        emotion="nod",
    )


def check_expiry(params: dict) -> ToolResult:
    """유통기한이 지났거나 EXPIRY_SOON_DAYS 이내로 임박한 재료를 확인한다."""
    _ = params
    items = load()
    if not items:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어.",
            emotion="sad",
        )

    today = date.today()
    expired: list[str] = []
    soon: list[str] = []
    has_expiry = False

    for item in items:
        expiry_str = item.get("expiry")
        if not expiry_str:
            continue
        has_expiry = True
        expiry_date = date.fromisoformat(expiry_str)
        days_left = (expiry_date - today).days

        if days_left < 0:
            expired.append(f"{item['name']}({abs(days_left)}일 지남)")
        elif days_left <= EXPIRY_SOON_DAYS:
            if days_left == 0:
                soon.append(f"{item['name']}(오늘까지)")
            else:
                soon.append(f"{item['name']}({days_left}일 남음)")

    if expired:
        expired_text = ", ".join(expired)
        if soon:
            soon_text = ", ".join(soon)
            return ToolResult(
                say=f"유통기한 지난 재료가 있어! {expired_text} 지났고, {soon_text} 임박했어.",
                emotion="shake",
            )
        return ToolResult(
            say=f"유통기한 지난 재료가 있어! {expired_text} 지났으니 쓰지 마.",
            emotion="shake",
        )

    if soon:
        soon_text = ", ".join(soon)
        return ToolResult(
            say=f"곧 유통기한이 다 되는 재료가 있어. {soon_text}이야.",
            emotion="curious",
        )

    if not has_expiry:
        return ToolResult(
            say="유통기한이 등록된 재료가 아직 없어.",
            emotion="nod",
        )

    return ToolResult(
        say="유통기한이 지났거나 임박한 재료는 없어. 다 괜찮아!",
        emotion="happy",
    )
