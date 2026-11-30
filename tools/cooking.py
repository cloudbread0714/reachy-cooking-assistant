"""요리 안내. (담당: 강준형)

단계 이동은 코드가 함. LLM 은 start_cooking 때 단계 만들어 줄 때만 씀.
"""

import json
import random
import re

from core.config import DATA_DIR
from core.schema import ToolResult
from rag.search import find_by_name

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


def _save_generated(recipe: str, steps: list[str]) -> None:
    """다음에 같은 요리면 같은 순서로 안내하게 저장. 형식은 data/recipes 와 같게."""
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    data = {"name": recipe, "ingredients": [], "optional": [], "tags": [], "time_min": None, "steps": steps}
    path = GENERATED_DIR / f"{_file_name(recipe)}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _find_steps(recipe: str, generated: list[str] | None) -> tuple[str, list[str] | None]:
    """레시피 데이터 → 전에 만든 것 → LLM 이 지금 만든 것 순서."""
    for folder in (None, GENERATED_DIR):  # None = data/recipes
        found = find_by_name(recipe, folder)
        if found and found.get("steps"):
            return found["name"], found["steps"]
    if generated:
        _save_generated(recipe, generated)
    return recipe, generated


def _say_step(lines: tuple[str, ...] = NEXT) -> str:
    n, total = _state["current_step"], len(_state["steps"])
    step = _state["steps"][n]
    if n == total - 1 and total > 1:
        lines = LAST
    return random.choice(lines).format(step=step)


def start_cooking(params: dict) -> ToolResult:
    recipe, steps = _find_steps(params["recipe"].strip(), params.get("steps"))
    if not steps:
        return ToolResult(say=f"앗, {recipe} 만드는 법을 못 찾았어. 다른 거 해볼까?", emotion="confused")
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
