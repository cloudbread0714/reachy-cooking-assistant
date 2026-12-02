"""사용자 식성·취향 관리. (담당: 김민석)"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.config import DATA_DIR
from core.schema import ToolResult

PREFERENCES_PATH = DATA_DIR / "settings.json"


def _normalize_terms(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = [x for x in raw if isinstance(x, str)]
    else:
        return []

    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        cleaned = " ".join(item.strip().split())
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def load_preferences(path: Path | None = None) -> dict[str, list[str]]:
    """저장된 선호(likes)·비선호(dislikes) 목록을 불러온다."""
    target = path or PREFERENCES_PATH
    if not target.exists():
        return {"likes": [], "dislikes": []}

    raw = target.read_text(encoding="utf-8").strip()
    if not raw:
        return {"likes": [], "dislikes": []}

    data = json.loads(raw)
    if not isinstance(data, dict):
        return {"likes": [], "dislikes": []}

    return {
        "likes": _normalize_terms(data.get("likes")),
        "dislikes": _normalize_terms(data.get("dislikes")),
    }


def save_preferences(prefs: dict[str, list[str]], path: Path | None = None) -> None:
    """선호·비선호 취향을 settings.json 에 저장한다 (기존 다른 설정 키는 유지)."""
    target = path or PREFERENCES_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    existing: dict[str, Any] = {}
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (json.JSONDecodeError, OSError):
            existing = {}

    existing["likes"] = _normalize_terms(prefs.get("likes"))
    existing["dislikes"] = _normalize_terms(prefs.get("dislikes"))
    target.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


def set_preference(params: dict, path: Path | None = None) -> ToolResult:
    """선호(like) 또는 비선호(dislike) 음식·맛 취향을 등록한다."""
    new_likes = _normalize_terms(params.get("like"))
    new_dislikes = _normalize_terms(params.get("dislike"))

    if not new_likes and not new_dislikes:
        return ToolResult(
            say="어떤 음식을 좋아하거나 잘 못 먹는지 다시 말해줄래?",
            emotion="confused",
        )

    prefs = load_preferences(path)
    likes = list(prefs["likes"])
    dislikes = list(prefs["dislikes"])

    for term in new_likes:
        if term in dislikes:
            dislikes.remove(term)
        if term not in likes:
            likes.append(term)

    for term in new_dislikes:
        if term in likes:
            likes.remove(term)
        if term not in dislikes:
            dislikes.append(term)

    save_preferences({"likes": likes, "dislikes": dislikes}, path)

    like_text = ", ".join(new_likes)
    dislike_text = ", ".join(new_dislikes)

    if new_likes and new_dislikes:
        return ToolResult(
            say=f"알겠어! {dislike_text}은 피하고, {like_text} 위주로 추천해줄게.",
            emotion="nod",
        )
    if new_dislikes:
        return ToolResult(
            say=f"알겠어! 앞으로 {dislike_text}은 피해서 추천해줄게.",
            emotion="nod",
        )
    return ToolResult(
        say=f"오 좋지! 앞으로 {like_text} 위주로 챙겨서 추천해줄게.",
        emotion="happy",
    )
