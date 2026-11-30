"""LLM 호출. (담당: 강준형)

Gemini 에 말(+사진)과 최근 대화를 보내고 JSON 응답을 Response 로 바꿈.
"""

import json
import time

from core.config import GEMINI_API_KEY, GEMINI_MODEL
from core.prompt import build_system_prompt
from core.schema import FALLBACK, Response, parse_response

MODEL = GEMINI_MODEL or "gemini-flash-latest"
TEMPERATURE = 0.4
MAX_HISTORY_TURNS = 4   # "두 번째 거 할래" 처럼 앞 대화 가리키는 말 이해용
RETRY_WAITS = (1, 3)    # 503(서버 붐빔) / 429(한도) 면 기다렸다 다시
TIMEOUT_SEC = 15        # 한 번 요청 최대 대기

_client = None
_history: list[tuple[str, str]] = []  # (사용자 말, 리치가 실제로 한 말)


def _get_client():
    global _client
    if _client is None:
        from google import genai
        from google.genai import types

        # 서버 느릴 때 무한 대기 안 하게 (멈춘 것처럼 보임)
        _client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=TIMEOUT_SEC * 1000))
    return _client


def remember(user_text: str, said: str) -> None:
    """main 이 턴 끝나고 호출. LLM reply 말고 실제로 말한 문장 저장 (추천·요리 단계는 코드가 말하니까)."""
    _history.append((user_text, said))
    del _history[:-MAX_HISTORY_TURNS]


def clear_history() -> None:
    _history.clear()


def _contents(user_text: str, image: bytes | None) -> list:
    from google.genai import types

    contents = []
    for user, said in _history:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user)]))
        # 맨 글자로 넣으면 모델이 따라서 JSON 없이 대답함
        model_json = json.dumps({"reply": said}, ensure_ascii=False)
        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=model_json)]))
    parts = [types.Part.from_text(text=user_text)]
    if image:
        parts.append(types.Part.from_bytes(data=image, mime_type="image/jpeg"))
    contents.append(types.Content(role="user", parts=parts))
    return contents


def _generate(contents: list, system: str) -> str:
    from google.genai import errors, types

    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        temperature=TEMPERATURE,
    )
    for wait in (*RETRY_WAITS, None):
        try:
            return _get_client().models.generate_content(model=MODEL, contents=contents, config=config).text or ""
        except errors.APIError as error:
            if error.code not in (429, 503) or wait is None:
                raise
            print(f"⚠️ Gemini {error.code}, {wait}초 뒤 다시")
            time.sleep(wait)
    return ""


def ask(user_text: str, context: dict, image: bytes | None = None) -> Response:
    """말(+사진 JPEG) → Response."""
    if not GEMINI_API_KEY:
        return Response(reply=f"(mock) {user_text}")  # 키 없으면 다른 모듈 테스트용

    raw = _generate(_contents(user_text, image), build_system_prompt(context))
    response = parse_response(raw)
    if response is FALLBACK:
        print(f"⚠️ LLM 응답 해석 실패: {raw!r}")  # 프롬프트 고칠 때 보기
        text = raw.strip()
        if text and not text.startswith(("{", "[", "`")):  # JSON 없이 문장만 온 경우 그대로 말함
            return Response(reply=text)
    return response
