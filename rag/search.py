"""레시피 검색 (RAG). (담당: 김민석)"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.config import DATA_DIR

try:
    from vision.names import normalize_ingredient
except ImportError:  # 단위 테스트 격리 환경 대비
    def normalize_ingredient(name: str) -> str:  # type: ignore[misc]
        return name.strip()


RECIPES_DIR = DATA_DIR / "recipes"

# 한국어 자연어 요청 → 연관 태그/재료/레시피 키워드 매핑
QUERY_SYNONYM_GROUPS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (
        ("매운", "매콤", "얼큰", "칼칼", "화끈"),
        (
            "매운", "매운맛", "매콤", "얼큰", "고추장", "고춧가루", "페퍼론치노",
            "김치", "제육", "떡볶이", "라볶이", "부대찌개", "순두부", "닭볶음탕", "닭갈비", "마파두부",
        ),
    ),
    (
        ("순한", "담백", "안매운", "부드러운"),
        ("순한", "담백", "크림", "계란", "두부", "감자", "미역국", "콩나물국", "팬케이크", "토스트", "오므라이스"),
    ),
    (
        ("간단", "초간단", "빠른", "금방", "쉬운"),
        ("간단", "초간단", "아침"),
    ),
    (
        ("국물", "찌개", "국", "탕", "전골", "따뜻한"),
        ("국", "국물", "찌개", "탕", "전골"),
    ),
    (
        ("면", "파스타", "국수", "라면", "스파게티"),
        ("면", "파스타", "국수", "라면", "라볶이", "잡채"),
    ),
    (
        ("밥", "볶음밥", "덮밥", "비빔밥", "김밥", "카레"),
        ("밥", "볶음밥", "덮밥", "비빔밥", "김밥", "오므라이스", "카레", "규동", "오야코동"),
    ),
    (
        ("다이어트", "가벼운", "샐러드", "저칼로리"),
        ("다이어트", "샐러드", "두부", "계란", "닭가슴살"),
    ),
    (
        ("디저트", "간식", "달달", "달콤", "아침", "브런치"),
        ("디저트", "간식", "아침", "달콤", "꿀", "바나나", "팬케이크", "토스트", "호떡"),
    ),
    (
        ("고기", "돼지고기", "소고기", "닭고기", "육류"),
        ("고기", "돼지고기", "소고기", "닭고기", "닭", "베이컨", "햄", "소시지", "제육", "불고기", "닭갈비", "규동"),
    ),
]


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def load_recipes(recipes_dir: Path | None = None) -> list[dict[str, Any]]:
    """data/recipes/*.json 전체 레시피를 읽어 리스트로 반환한다."""
    target_dir = recipes_dir or RECIPES_DIR
    if not target_dir.exists():
        return []

    recipes: list[dict[str, Any]] = []
    for path in sorted(target_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            recipe = dict(data)
            recipe["_slug"] = path.stem.lower()
            recipes.append(recipe)
    return recipes


def find_by_name(name: str, recipes_dir: Path | None = None) -> dict[str, Any] | None:
    """레시피 이름(또는 영문 파일명)으로 단일 레시피를 찾아 반환한다."""
    if not isinstance(name, str) or not name.strip():
        return None

    target_raw = name.strip().lower()
    target_compact = _compact(name)
    recipes = load_recipes(recipes_dir)

    # 1) 정확 일치 또는 영문 slug 일치
    for recipe in recipes:
        if recipe["name"].strip().lower() == target_raw or recipe.get("_slug") == target_raw:
            return {k: v for k, v in recipe.items() if k != "_slug"}

    # 2) 공백 제거 후 일치 (예: "알리오올리오" -> "알리오 올리오")
    for recipe in recipes:
        if _compact(recipe["name"]) == target_compact:
            return {k: v for k, v in recipe.items() if k != "_slug"}

    # 3) 부분 포함 일치 (가장 길이가 가까운 항목 우선)
    partial_matches = [
        recipe for recipe in recipes if target_compact in _compact(recipe["name"])
    ]
    if partial_matches:
        best = min(partial_matches, key=lambda r: len(_compact(r["name"])))
        return {k: v for k, v in best.items() if k != "_slug"}

    return None


def _score_query(recipe: dict[str, Any], query: str) -> float:
    """사용자 질의(예: '매운 거', '간단한 아침')와 레시피의 연관도를 0.0~1.0으로 계산한다."""
    q_compact = _compact(query)
    if not q_compact:
        return 0.0

    name_compact = _compact(recipe.get("name", ""))
    tags = [str(t) for t in recipe.get("tags", [])]
    tags_compact = [_compact(t) for t in tags]
    ingredients_compact = [_compact(i) for i in recipe.get("ingredients", [])]
    optional_compact = [_compact(i) for i in recipe.get("optional", [])]
    searchable_blob = " ".join([name_compact, *tags_compact, *ingredients_compact, *optional_compact])

    # '안 매운 / 순한' 요청 시 매운맛 레시피 제외
    if any(k in q_compact for k in ("안매운", "순한", "담백")):
        if any("매운" in t or "매콤" in t for t in tags_compact):
            return 0.0

    score = 0.0

    # 1) 질의 토큰 직접 매칭 (예: "한식", "양식", "파스타", "김치")
    tokens = [
        _compact(tok)
        for tok in re.split(r"[\s,./!?]+", query)
        if len(_compact(tok)) >= 2 and _compact(tok) not in {"요리", "음식", "추천", "만들기"}
    ]
    for tok in tokens:
        if tok in name_compact:
            score += 0.55
        elif any(tok in t for t in tags_compact):
            score += 0.45
        elif any(tok in ing for ing in ingredients_compact):
            score += 0.40
        elif any(tok in opt for opt in optional_compact):
            score += 0.25

    # 2) 동의어/의도 그룹 매칭 (예: "매운 거" -> 매운맛/김치/고추장 등)
    for triggers, targets in QUERY_SYNONYM_GROUPS:
        if any(trig in q_compact for trig in triggers):
            hits = sum(1 for kw in targets if _compact(kw) in searchable_blob)
            if hits > 0:
                score += min(0.75, 0.35 + 0.15 * hits)

    # 3) 조리 시간 조건 반영
    time_min = recipe.get("time_min")
    if isinstance(time_min, int):
        if any(k in q_compact for k in ("간단", "초간단", "빠른", "금방", "15분")) and time_min <= 15:
            score += 0.35

    return min(1.0, score)


def search_recipes(
    available_ingredients: list[str],
    query: str | None = None,
    top_k: int = 3,
    recipes_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """보유 재료와 선택적 질의 조건으로 추천 레시피 상위 top_k개를 반환한다."""
    owned = {
        normalize_ingredient(item)
        for item in available_ingredients
        if isinstance(item, str) and item.strip()
    }
    if not owned:
        return []

    cleaned_query = query.strip() if isinstance(query, str) and query.strip() else None
    ranked: list[tuple[float, int, int, str, dict[str, Any]]] = []

    for recipe in load_recipes(recipes_dir):
        req = [normalize_ingredient(x) for x in recipe.get("ingredients", []) if isinstance(x, str)]
        opt = [normalize_ingredient(x) for x in recipe.get("optional", []) if isinstance(x, str)]
        if not req:
            continue

        matched_req = [x for x in req if x in owned]
        missing_req = [x for x in req if x not in owned]
        matched_opt = [x for x in opt if x in owned]

        # 가진 재료가 하나도 겹치지 않으면 제외
        if not matched_req and not matched_opt:
            continue

        req_ratio = len(matched_req) / len(req)
        complete_bonus = 0.20 if not missing_req else 0.0
        opt_bonus = min(0.15, 0.05 * len(matched_opt))
        base_score = req_ratio * 0.65 + complete_bonus + opt_bonus

        if not matched_req:
            base_score *= 0.4

        if cleaned_query is not None:
            q_score = _score_query(recipe, cleaned_query)
            if q_score <= 0.0:
                continue
            total_score = base_score * 0.6 + q_score * 0.4
        else:
            total_score = base_score

        result_item = {k: v for k, v in recipe.items() if k != "_slug"}
        result_item["matched_ingredients"] = matched_req + [
            x for x in matched_opt if x not in matched_req
        ]
        result_item["missing_ingredients"] = missing_req
        result_item["score"] = round(total_score, 4)

        time_val = recipe.get("time_min") if isinstance(recipe.get("time_min"), int) else 999
        ranked.append((total_score, -len(missing_req), -time_val, recipe["name"], result_item))

    ranked.sort(key=lambda row: (-row[0], -row[1], -row[2], row[3]))
    return [row[4] for row in ranked[: max(1, top_k)]]
