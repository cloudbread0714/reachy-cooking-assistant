"""음식 추천. (담당: 김민석)"""

from __future__ import annotations

from core.schema import ToolResult
from rag.search import search_recipes
from tools import ingredients


def recommend_recipe(params: dict) -> ToolResult:
    """가진 재료와 선택적 취향(query)을 바탕으로 레시피 2~3개를 추천한다."""
    fridge_items = ingredients.load()
    available_names = [
        item["name"]
        for item in fridge_items
        if isinstance(item.get("name"), str) and item["name"].strip()
    ]

    if not available_names:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어. 재료를 먼저 알려줄래?",
            emotion="sad",
        )

    raw_query = params.get("query")
    query = raw_query.strip() if isinstance(raw_query, str) and raw_query.strip() else None

    matches = search_recipes(available_names, query=query, top_k=3)
    if not matches:
        if query:
            return ToolResult(
                say=f"가진 재료로 만들 수 있는 '{query}' 레시피를 못 찾았어.",
                emotion="sad",
            )
        return ToolResult(
            say="가진 재료로 만들 수 있는 레시피를 못 찾았어.",
            emotion="sad",
        )

    formatted_list: list[str] = []
    for recipe in matches:
        matched = recipe.get("matched_ingredients") or []
        if matched:
            used_text = ", ".join(matched[:3])
            formatted_list.append(f"{recipe['name']}({used_text} 활용)")
        else:
            formatted_list.append(recipe["name"])

    joined = ", ".join(formatted_list)
    return ToolResult(
        say=f"가진 재료로 만들 수 있는 요리로 {joined} 추천할게! 뭐 만들어 볼까?",
        emotion="curious",
    )
