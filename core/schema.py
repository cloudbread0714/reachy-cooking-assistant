"""데이터 약속 (노션 ④). 모든 모듈이 이 파일 기준. 바꾸면 단톡방 공유. (관리: 강유진)"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# 감정 추가 시 motion/emotions.py 에도 동작 추가
EMOTIONS: tuple[str, ...] = (
    "happy",     # 기쁨, 칭찬, 인사
    "sad",       # 위로, 아쉬움
    "curious",   # 궁금, 제안
    "confused",  # 못 알아들음
    "nod",       # 알겠어
    "shake",     # 안 돼 (유통기한 지남 등)
    "think",     # 생각 중
    "excited",   # 신남 (요리 시작)
)
DEFAULT_EMOTION = "nod"

# action 이름 → 필수 params
ACTIONS: dict[str, tuple[str, ...]] = {
    # 재료 관리 (김민석)
    "add_ingredient": ("name",),          # expiry: "YYYY-MM-DD" 또는 None
    "remove_ingredient": ("name",),
    "list_ingredients": (),
    "check_expiry": (),
    # 음식 추천 & 취향 관리 (김민석)
    "recommend_recipe": (),               # query: 선택 ("매운 거")
    "set_preference": (),                 # like / dislike: 선택
    # 요리 안내 (강준형)
    "start_cooking": ("recipe",),         # steps: 선택 (레시피 데이터에 없을 때)
    "next_step": (),
    "prev_step": (),
    "repeat_step": (),
    "stop_cooking": (),
}

EXPIRY_SOON_DAYS = 3  # 임박 기준 (임시, 2차 회의에서 결정)


@dataclass
class Action:
    name: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Response:
    """LLM 응답."""

    reply: str
    emotion: str = DEFAULT_EMOTION
    action: Action | None = None


@dataclass
class ToolResult:
    """action 결과. 값 있으면 LLM reply/emotion 대신 사용. (예: 재료 목록은 코드가 직접 말함)"""

    say: str | None = None
    emotion: str | None = None


FALLBACK = Response(reply="다시 말해줄래?", emotion="confused", action=None)


# 이모지는 TTS 가 이상하게 읽음. 로컬 LLM(gemma3:4b)이 금지해도 가끔 넣어서 코드로 지움
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def strip_emoji(text: str) -> str:
    """이모지와 소리로 읽으면 이상한 기호 제거. 로컬 LLM 이 reply 끝에 "}))" 같은 JSON 조각을 섞은 적 있음."""
    text = re.sub(r"[{}\[\]`]+|\)+\s*$", "", _EMOJI.sub("", text))
    return re.sub(r"\s{2,}", " ", text).strip()


def _strip_code_fence(text: str) -> str:
    match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    return match.group(1) if match else text


def parse_response(raw: str) -> Response:
    """LLM 원문 → Response. 예외 처리 규칙(노션 ④-6) 전부 여기서."""
    try:
        data = json.loads(_strip_code_fence(raw).strip())
    except (json.JSONDecodeError, TypeError):
        return FALLBACK
    if not isinstance(data, dict):
        return FALLBACK

    reply = data.get("reply")
    if not isinstance(reply, str) or not strip_emoji(reply):
        return FALLBACK

    emotion = data.get("emotion")
    if emotion not in EMOTIONS:
        emotion = DEFAULT_EMOTION

    return Response(reply=strip_emoji(reply), emotion=emotion, action=_parse_action(data.get("action")))


def _parse_action(raw: Any) -> Action | None:
    """모르는 action, 필수 params 없는 action → None (무시)."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    if not isinstance(name, str) or name not in ACTIONS:
        return None
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        return None
    if any(params.get(key) in (None, "") for key in ACTIONS[name]):
        return None
    if name == "start_cooking":
        params = {**params, "steps": _clean_steps(params.get("steps"))}
    return Action(name=name, params=params)


MAX_STEPS = 20


def _clean_steps(steps: Any) -> list[str] | None:
    """LLM 이 만든 요리 단계 검사. 이상하면 None (→ 데이터에서 찾거나 다시 묻기)."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        return None
    if not all(isinstance(s, str) and s.strip() for s in steps):
        return None
    return [s.strip() for s in steps]
