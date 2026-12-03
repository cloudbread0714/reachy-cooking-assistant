"""요리 안내. (담당: 강준형, 재료 검증 연동: 김민석)

단계 이동은 코드가 함. LLM 은 start_cooking 때 단계 만들어 줄 때만 씀.
"""

import json
import random
import re
from datetime import date

from core.config import DATA_DIR
from core.schema import ToolResult
from rag.search import find_by_name
from tools import ingredients
from vision.names import ALIASES, known_names, normalize_ingredient

GENERATED_DIR = DATA_DIR / "generated_recipes"  # LLM 이 만든 레시피 (각자 로컬)

_state: dict = {"cooking": False, "recipe": "", "steps": [], "current_step": 0}

NOT_COOKING = ToolResult(say="어 우리 아직 요리 시작 안 했어! 뭐 만들어볼까?", emotion="curious")

# 매번 같은 말이면 딱딱하니까 섞어서 말함
NEXT = ("좋아, 다음은 {step}", "잘했어! 이제 {step}", "오케이, 그다음엔 {step}", "굿! 이번엔 {step}")
LAST = ("이제 마지막이야! {step}", "거의 다 왔어! 마지막으로 {step}")
DONE = ("와 {recipe} 완성! 진짜 수고했어, 맛있게 먹어!", "짜잔, {recipe} 다 됐다! 고생 많았어, 맛있게 먹어~")


def _reset() -> None:
    _state.update(cooking=False, recipe="", steps=[], current_step=0)


def as_context() -> dict | None:
    """프롬프트에 넣을 요리 상태. 요리 중 아니면 None."""
    if not _state["cooking"]:
        return None
    n = _state["current_step"]
    return {
        "recipe": _state["recipe"],
        "current_step": n + 1,  # 사람 기준 1부터
        "total_steps": len(_state["steps"]),
        "step": _state["steps"][n],
    }


def _file_name(recipe: str) -> str:
    return re.sub(r"[^\w-]", "", recipe) or "recipe"


def _save_generated(recipe: str, steps: list[str], required: list[str] | None = None) -> None:
    """다음에 같은 요리면 같은 순서로 안내하게 저장. 형식은 data/recipes 와 같게."""
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "name": recipe,
        "ingredients": list(required or []),
        "optional": [],
        "tags": [],
        "time_min": None,
        "steps": steps,
    }
    path = GENERATED_DIR / f"{_file_name(recipe)}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# 레시피 데이터엔 없지만 요리 이름에 자주 나오는 주재료
EXTRA_MAIN = ("연어", "새우", "고등어", "오징어", "문어", "전복", "관자", "장어", "양고기", "오리", "랍스터")


def _guess_required(recipe: str) -> list[str]:
    """LLM 이 재료 안 줬을 때 요리 이름에서 주재료 추측. ("연어 스테이크" → 연어)"""
    compact = recipe.replace(" ", "")
    candidates = sorted({*known_names(), *ALIASES, *EXTRA_MAIN}, key=len, reverse=True)
    found: list[str] = []
    for word in candidates:
        if len(word) >= 2 and word in compact and not any(word in f for f in found):
            found.append(word)
    return list(dict.fromkeys(normalize_ingredient(w) for w in found))


def _find_recipe_info(
    recipe: str,
    generated: list[str] | None,
    generated_ingredients: list[str] | None = None,
) -> tuple[str, list[str] | None, list[str], bool]:
    """레시피 데이터 → 전에 만든 것 → LLM 이 지금 만든 것 순서로 (이름, 단계, 필수재료, 신규생성여부) 반환."""
    for folder in (None, GENERATED_DIR):  # None = data/recipes
        found = find_by_name(recipe, folder)
        if found and found.get("steps"):
            req = [x.strip() for x in found.get("ingredients") or [] if isinstance(x, str) and x.strip()]
            if not req and folder is not None:  # 예전에 재료 없이 저장된 생성 레시피
                req = _guess_required(found["name"])
            return found["name"], found["steps"], req, False

    req_list = [
        x.strip() for x in (generated_ingredients or []) if isinstance(x, str) and x.strip()
    ]
    if not req_list:  # 재료 확인 없이 요리 시작하는 것 막기
        req_list = _guess_required(recipe)
    return recipe, generated, req_list, True


def _usable_owned_ingredients() -> set[str]:
    """냉장고에서 소비기한이 지나지 않은 보유 재료 표준 이름 집합을 반환한다."""
    today_iso = date.today().isoformat()
    owned: set[str] = set()
    for item in ingredients.load():
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        expiry = item.get("expiry")
        if isinstance(expiry, str) and expiry.strip() and expiry.strip() < today_iso:
            continue
        owned.add(normalize_ingredient(raw_name))
    return owned


def _check_missing_ingredients(required: list[str]) -> list[str]:
    """필수 재료 중 현재 냉장고에 없는 재료 목록을 반환한다."""
    if not required:
        return []
    owned = _usable_owned_ingredients()
    missing: list[str] = []
    seen: set[str] = set()
    for req in required:
        norm = normalize_ingredient(req)
        if norm and norm not in owned and req not in seen:
            seen.add(req)
            missing.append(req)
    return missing


def _particle(word: str, batchim: str, no_batchim: str) -> str:
    """받침 있으면 batchim, 없으면 no_batchim. ("두부조림" → 은, "계란말이" → 는)"""
    last = word[-1] if word else ""
    if "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0:
        return batchim
    return no_batchim


def _subject_particle(word: str) -> str:
    return _particle(word, "이", "가")


def _say_step(lines: tuple[str, ...] = NEXT) -> str:
    n, total = _state["current_step"], len(_state["steps"])
    step = _state["steps"][n]
    if n == total - 1 and total > 1:
        lines = LAST
    return random.choice(lines).format(step=step)


def start_cooking(params: dict) -> ToolResult:
    raw_ingredients = params.get("ingredients")
    gen_ingredients = raw_ingredients if isinstance(raw_ingredients, list) else None

    recipe, steps, required, is_new = _find_recipe_info(
        params["recipe"].strip(),
        params.get("steps"),
        gen_ingredients,
    )

    missing = _check_missing_ingredients(required)
    if missing:
        missing_text = ", ".join(missing)
        particle = _subject_particle(missing[-1])
        return ToolResult(
            say=f"지금 {missing_text}{particle} 없어서 {recipe}{_particle(recipe, "은", "는")} 만들 수 없어. 다른 거 만들어볼까?",
            emotion="shake",
        )

    if not steps:
        return ToolResult(say=f"앗, {recipe} 만드는 법을 못 찾았어. 다른 거 해볼까?", emotion="confused")

    if is_new and not required:  # 재료를 하나도 못 알아내면 확인 없이 시작하지 않음
        return ToolResult(
            say=f"{recipe}에 어떤 재료가 필요한지 모르겠어. 주재료를 알려줄래?",
            emotion="curious",
        )

    if is_new:
        _save_generated(recipe, steps, required)

    _state.update(cooking=True, recipe=recipe, steps=list(steps), current_step=0)
    first = f"{recipe} 같이 만들어보자! 총 {len(steps)}단계야. 먼저 {steps[0]}"
    return ToolResult(say=first, emotion="excited")


def next_step(params: dict) -> ToolResult:
    if not _state["cooking"]:
        return NOT_COOKING
    if _state["current_step"] >= len(_state["steps"]) - 1:
        recipe = _state["recipe"]
        _reset()
        return ToolResult(say=random.choice(DONE).format(recipe=recipe), emotion="happy")
    _state["current_step"] += 1
    return ToolResult(say=_say_step(), emotion="nod")


def prev_step(params: dict) -> ToolResult:
    if not _state["cooking"]:
        return NOT_COOKING
    if _state["current_step"] == 0:
        return ToolResult(say=_say_step(("지금이 첫 단계야! {step}",)), emotion="nod")
    _state["current_step"] -= 1
    return ToolResult(say=_say_step(("아까는 이거였어. {step}", "앞 단계는 이거야. {step}")), emotion="nod")


def repeat_step(params: dict) -> ToolResult:
    if not _state["cooking"]:
        return NOT_COOKING
    return ToolResult(say=_say_step(("다시 말해줄게. {step}", "지금은 이거 하면 돼. {step}")), emotion="nod")


def stop_cooking(params: dict) -> ToolResult:
    if not _state["cooking"]:
        return NOT_COOKING
    recipe = _state["recipe"]
    _reset()
    return ToolResult(say=f"알겠어, {recipe}는 여기서 멈출게. 다음에 또 같이 하자!", emotion="nod")
