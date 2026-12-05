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


def _sort_by_expiry(items: list[dict[str, str | None]]) -> list[dict[str, str | None]]:
    """소비기한이 짧은 순서(마감임박 1순위, 미등록 후순위)로 정렬한다."""
    return sorted(
        items,
        key=lambda item: (
            item.get("expiry") is None,
            item.get("expiry") or "9999-12-31",
            item["name"] or "",
        ),
    )


def load() -> list[dict[str, str | None]]:
    """data/ingredients.json 을 읽어 소비기한 우선순위(짧은 순)로 정렬된 목록을 반환한다.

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

    validated = [_validate_item(item) for item in data]
    return _sort_by_expiry(validated)


def _save(items: list[dict[str, str | None]]) -> None:
    """재료 목록을 소비기한 우선순위 순으로 정렬해 원자적으로 저장한다."""
    ordered = _sort_by_expiry(items)
    INGREDIENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(ordered, ensure_ascii=False, indent=2) + "\n"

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


def _collect_expiry_warnings(
    items: list[dict[str, str | None]],
    today: date | None = None,
) -> tuple[list[str], list[str], bool]:
    """(소비기한 경과 목록, EXPIRY_SOON_DAYS 이내 임박 목록, 기한 등록 여부)를 반환한다."""
    base_day = today or date.today()
    expired: list[str] = []
    soon: list[str] = []
    has_expiry = False

    for item in items:
        expiry_str = item.get("expiry")
        if not expiry_str:
            continue
        has_expiry = True
        expiry_date = date.fromisoformat(expiry_str)
        days_left = (expiry_date - base_day).days

        if days_left < 0:
            expired.append(f"{item['name']}({abs(days_left)}일 지남)")
        elif days_left <= EXPIRY_SOON_DAYS:
            if days_left == 0:
                soon.append(f"{item['name']}(오늘까지)")
            else:
                soon.append(f"{item['name']}({days_left}일 남음)")

    return expired, soon, has_expiry


def get_expiry_alert(today: date | None = None) -> ToolResult | None:
    """소비기한 경과 또는 EXPIRY_SOON_DAYS(3일) 이내 마감임박 재료가 있으면 자동 알림 ToolResult를 반환한다."""
    items = load()
    if not items:
        return None

    expired, soon, _ = _collect_expiry_warnings(items, today=today)
    if expired:
        expired_text = ", ".join(expired)
        if soon:
            soon_text = ", ".join(soon)
            return ToolResult(
                say=f"소비기한 지난 재료가 있어! {expired_text} 지났고, {soon_text} 마감 임박했어.",
                emotion="shake",
            )
        return ToolResult(
            say=f"소비기한 지난 재료가 있어! {expired_text} 지났으니 쓰지 마.",
            emotion="shake",
        )

    if soon:
        soon_text = ", ".join(soon)
        return ToolResult(
            say=f"소비기한이 {EXPIRY_SOON_DAYS}일 이내로 임박한 재료가 있어! {soon_text} 먼저 써야 해.",
            emotion="curious",
        )

    return None


def add_ingredient(params: dict) -> ToolResult:
    """재료를 추가하고, 중복 재료가 있으면 소비기한이 짧은 순으로 우선순위를 배치한다."""
    raw_name = params.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return ToolResult(say="어떤 재료를 추가할지 말해줄래?", emotion="confused")

    name = normalize_ingredient(raw_name)

    try:
        parsed_expiry = _parse_iso_date(params.get("expiry"))
    except ValueError:
        return ToolResult(
            say=f"{name} 소비기한 형식이 맞지 않아. YYYY-MM-DD 형태로 다시 알려줄래?",
            emotion="confused",
        )

    expiry_str = parsed_expiry.isoformat() if parsed_expiry is not None else None
    items = load()

    # 기한 미등록 상태로 먼저 넣었던 동일 재료에 뒤이어 소비기한을 알려준 경우만 기존 항목 보완
    filled_unset = False
    if expiry_str is not None:
        for item in items:
            if item["name"] == name and item["expiry"] is None:
                item["expiry"] = expiry_str
                filled_unset = True
                break

    if not filled_unset:
        items.append({"name": name, "expiry": expiry_str})

    ordered = _sort_by_expiry(items)
    _save(ordered)

    same_items = [item for item in ordered if item["name"] == name]

    if expiry_str is None:
        if len(same_items) > 1 and same_items[0]["expiry"]:
            return ToolResult(
                say=(
                    f"{name} 추가했어. 기존 {name}({same_items[0]['expiry']}까지) 소비기한이 있어서 "
                    f"그거부터 먼저 써야 해! 새 {name} 소비기한은 언제까지야?"
                ),
                emotion="curious",
            )
        return ToolResult(
            say=f"{name} 추가했어. 소비기한은 언제까지야?",
            emotion="curious",
        )

    days_left = (parsed_expiry - date.today()).days if parsed_expiry is not None else 999
    if days_left < 0:
        return ToolResult(
            say=f"{name} 등록했는데 소비기한({expiry_str})이 이미 지났어! 쓰지 말고 버려야 해.",
            emotion="shake",
        )

    # 동일 재료가 2개 이상인 경우 소비기한 짧은 순 우선순위 안내
    if len(same_items) > 1:
        first_expiry = same_items[0]["expiry"]
        if first_expiry == expiry_str:
            second_expiry = same_items[1]["expiry"]
            extra = f"({second_expiry}까지)" if second_expiry else "(기한 미등록)"
            return ToolResult(
                say=(
                    f"{name} 추가했어. 새로 넣은 {name}({expiry_str}까지) 소비기한이 "
                    f"기존 {name}{extra}보다 짧아서 1순위로 먼저 써야 해!"
                ),
                emotion="curious",
            )
        return ToolResult(
            say=(
                f"{name} 추가했어. 총 {len(same_items)}개인데 기존 {name}({first_expiry}까지) "
                f"소비기한이 더 짧아서 그거부터 먼저 써야 해!"
            ),
            emotion="nod",
        )

    if days_left <= EXPIRY_SOON_DAYS:
        return ToolResult(
            say=f"{name} 추가했어. 소비기한이 {expiry_str}까지로 {EXPIRY_SOON_DAYS}일 이내라 먼저 써야 해!",
            emotion="curious",
        )

    return ToolResult(
        say=f"{name} 추가했어. 소비기한은 {expiry_str}까지야.",
        emotion="nod",
    )


def remove_ingredient(params: dict) -> ToolResult:
    """냉장고 목록에서 소비기한이 가장 짧은 1순위 재료를 우선 차감한다."""
    raw_name = params.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return ToolResult(say="어떤 재료를 뺄지 말해줄래?", emotion="confused")

    name = normalize_ingredient(raw_name)
    items = load()  # 이미 소비기한 오름차순(1순위 먼저) 정렬됨

    removed_item: dict[str, str | None] | None = None
    remaining: list[dict[str, str | None]] = []
    for item in items:
        if removed_item is None and item["name"] == name:
            removed_item = item
            continue
        remaining.append(item)

    if removed_item is None:
        return ToolResult(
            say=f"냉장고에 {name}는 없어.",
            emotion="shake",
        )

    _save(remaining)

    left_same = [item for item in remaining if item["name"] == name]
    if left_same:
        removed_exp = f"({removed_item['expiry']}까지)" if removed_item["expiry"] else ""
        next_exp = f"{left_same[0]['expiry']}까지" if left_same[0]["expiry"] else "소비기한 미등록"
        return ToolResult(
            say=f"소비기한이 가장 짧은 {name}{removed_exp}부터 뺐어. 남은 {name}는 {next_exp}야.",
            emotion="nod",
        )

    return ToolResult(
        say=f"{name} 목록에서 뺐어.",
        emotion="nod",
    )


def list_ingredients(params: dict) -> ToolResult:
    """저장된 냉장고 재료 목록을 소비기한 우선순위 순으로 안내하고 임박 재료를 자동 알림한다."""
    _ = params
    items = load()
    if not items:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어.",
            emotion="sad",
        )

    # 날짜까지 다 읽으면 안내 방송 같아서, 이름만 말하고 급한 것만 따로 말함
    names = list(dict.fromkeys(item["name"] for item in items))  # 소비기한 짧은 순, 같은 재료는 한 번
    today = date.today()
    expired: list[str] = []
    soon: list[tuple[str, str]] = []
    for item in items:
        if not item.get("expiry"):
            continue
        days_left = (date.fromisoformat(item["expiry"]) - today).days
        name = item["name"]
        if days_left < 0 and name not in expired:
            expired.append(name)
        elif 0 <= days_left <= EXPIRY_SOON_DAYS and name not in expired and all(n != name for n, _ in soon):
            soon.append((name, "오늘까지라" if days_left == 0 else f"{days_left}일밖에 안 남았으니"))
    have = f"냉장고에 {', '.join(names)} 있어."

    if expired:
        last = expired[-1]
        return ToolResult(
            say=f"{have} 근데 {', '.join(expired)}{_topic(last)} 소비기한이 지났어. 먹지 말고 버려줘!",
            emotion="shake",
        )

    if soon:
        name, left = soon[0]
        extra = f" {', '.join(n for n, _ in soon[1:])}도 곧이야." if len(soon) > 1 else ""
        return ToolResult(
            say=f"{have} {name}{_topic(name)} {left} 먼저 써줘!{extra}",
            emotion="curious",
        )

    return ToolResult(say=have, emotion="nod")


def _topic(word: str) -> str:
    """받침 있으면 "은", 없으면 "는"."""
    last = word[-1] if word else ""
    return "은" if "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 else "는"


def check_expiry(params: dict) -> ToolResult:
    """소비기한이 지났거나 EXPIRY_SOON_DAYS(3일) 이내로 임박한 재료를 확인한다."""
    _ = params
    items = load()
    if not items:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어.",
            emotion="sad",
        )

    alert = get_expiry_alert()
    if alert is not None:
        return alert

    _, _, has_expiry = _collect_expiry_warnings(items)
    if not has_expiry:
        return ToolResult(
            say="소비기한이 등록된 재료가 아직 없어.",
            emotion="nod",
        )

    return ToolResult(
        say="소비기한이 지났거나 임박한 재료는 없어. 다 괜찮아!",
        emotion="happy",
    )
