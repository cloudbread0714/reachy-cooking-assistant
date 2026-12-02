"""음식 추천. (담당: 김민석)"""

from __future__ import annotations

from core.schema import EXPIRY_SOON_DAYS, ToolResult
from rag.search import search_recipes
from tools import ingredients, preferences


def recommend_recipe(params: dict) -> ToolResult:
    """가진 재료, 소비기한 마감임박 우선순위, 선택적 취향(query)을 바탕으로 레시피 2~3개를 추천한다."""
    fridge_items = ingredients.load()
    valid_items = [
        item
        for item in fridge_items
        if isinstance(item.get("name"), str) and item["name"].strip()
    ]

    if not valid_items:
        return ToolResult(
            say="냉장고에 등록된 재료가 없어. 재료를 먼저 알려줄래?",
            emotion="sad",
        )

    raw_query = params.get("query")
    query = raw_query.strip() if isinstance(raw_query, str) and raw_query.strip() else None
    prefs = preferences.load_preferences()
    likes = prefs["likes"]
    dislikes = prefs["dislikes"]

    matches = search_recipes(valid_items, query=query, top_k=3, likes=likes, dislikes=dislikes)
    if not matches:
        if query:
            return ToolResult(
                say=f"가진 재료로 만들 수 있는 '{query}' 레시피를 못 찾았어.",
                emotion="sad",
            )
        if dislikes:
            return ToolResult(
                say=f"가진 재료로는 {", ".join(dislikes)} 말고 만들 수 있는 레시피를 못 찾았어.",
                emotion="sad",
            )
        return ToolResult(
            say="가진 재료로 만들 수 있는 레시피를 못 찾았어.",
            emotion="sad",
        )

    formatted_list: list[str] = []
    priority_entries: list[dict] = []
    seen_priority: set[str] = set()

    for recipe in matches:
        matched = recipe.get("matched_ingredients") or []
        if matched:
            used_text = ", ".join(matched[:3])
            formatted_list.append(f"{recipe['name']}({used_text} 활용)")
        else:
            formatted_list.append(recipe["name"])

        for urgent in recipe.get("urgent_ingredients") or []:
            u_name = urgent["name"]
            if u_name not in seen_priority:
                seen_priority.add(u_name)
                priority_entries.append(urgent)

    priority_entries.sort(key=lambda item: item["days_left"])
    joined = ", ".join(formatted_list)

    if priority_entries:
        top_item = priority_entries[0]
        if top_item["days_left"] <= EXPIRY_SOON_DAYS:
            prefix = (
                f"소비기한이 임박한 {top_item['name']}({top_item['expiry']}까지)부터 먼저 쓰는 게 좋아! "
            )
        else:
            prefix = (
                f"소비기한이 가장 짧은 {top_item['name']}({top_item['expiry']}까지) 우선으로 쓰면 좋아! "
            )
    else:
        prefix = ""

    pref_clauses: list[str] = []
    if dislikes:
        pref_clauses.append(f"{", ".join(dislikes)}은 빼고")
    matched_like_labels: list[str] = []
    for recipe in matches:
        for label in recipe.get("matched_preferences") or []:
            if label not in matched_like_labels:
                matched_like_labels.append(label)
    if matched_like_labels:
        pref_clauses.append(f"{", ".join(matched_like_labels)} 취향 맞춰서")
    pref_note = f"{" ".join(pref_clauses)} " if pref_clauses else ""

    return ToolResult(
        say=f"{prefix}{pref_note}가진 재료로 만들 수 있는 요리로 {joined} 추천할게! 뭐 만들어 볼까?",
        emotion="curious",
    )
