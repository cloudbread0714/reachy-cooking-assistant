"""LLM 호출. (담당: 강준형, 로컬 LLM 연결: 강유진)

말(+사진)과 최근 대화를 보내고 JSON 응답을 Response 로 바꿈.
- 기본은 Ollama 로컬 gemma3:4b (M4 노트북에서 텍스트 1.4초 vs Gemini 무료 7초, 직접 측정)
- Ollama 가 안 켜져 있거나(Windows 등) 오류 나면 그 턴은 Gemini 로 넘어감
- LLM_BACKEND=gemini 면 처음부터 Gemini 만 씀
"""

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.request

from core.config import GEMINI_API_KEY, GEMINI_MODEL, LLM_BACKEND, OLLAMA_MODEL, OLLAMA_URL
from core.prompt import build_system_prompt, state_text
from core.schema import FALLBACK, Response, parse_response

MODEL = GEMINI_MODEL or "gemini-flash-latest"
TEMPERATURE = 0.4
MAX_HISTORY_TURNS = 4   # "두 번째 거 할래" 처럼 앞 대화 가리키는 말 이해용
RETRY_WAITS = (1, 3)    # 503(서버 붐빔) / 429(한도) 면 기다렸다 다시
TIMEOUT_SEC = 15        # 한 번 요청 최대 대기
OLLAMA_TIMEOUT_SEC = 30  # 로컬은 사진 질문이 4~5초, 처음 로딩이 10초 정도
OLLAMA_KEEP_ALIVE = "30m"  # 시연 중에 모델이 메모리에서 내려가지 않게

log = logging.getLogger(__name__)
_ollama_down = False  # 연결 자체가 안 되면 (설치 안 됨) 이후 턴은 바로 Gemini
last_backend: str | None = None  # 이번 턴에 실제로 대답한 모델 (느릴 때 원인 보기용)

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


def use_ollama() -> bool:
    return LLM_BACKEND == "ollama" and not _ollama_down


def _ollama_messages(user_text: str, image: bytes | None, system: str) -> list[dict]:
    messages = [{"role": "system", "content": system}]
    for user, said in _history:
        messages.append({"role": "user", "content": user})
        messages.append({"role": "assistant", "content": json.dumps({"reply": said}, ensure_ascii=False)})
    last = {"role": "user", "content": user_text}
    if image:
        last["images"] = [base64.b64encode(image).decode()]
    messages.append(last)
    return messages


def _ollama_post(path: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        OLLAMA_URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _ollama(user_text: str, image: bytes | None, system: str) -> str:
    """Ollama /api/chat. 5xx 는 한 번 다시 (측정 중 한 번 500 이 났었음)."""
    global _ollama_down
    body = {
        "model": OLLAMA_MODEL,
        "messages": _ollama_messages(user_text, image, system),
        "format": "json",
        "stream": False,
        "options": {"temperature": TEMPERATURE},
        "keep_alive": OLLAMA_KEEP_ALIVE,
    }
    for attempt in range(2):
        try:
            return _ollama_post("/api/chat", body, OLLAMA_TIMEOUT_SEC)["message"]["content"]
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 1:
                raise
        except urllib.error.URLError:  # 연결 거부 = Ollama 안 켜짐. 다음 턴부터는 바로 Gemini
            _ollama_down = True
            raise
    return ""


def warm_up() -> None:
    """프로그램 시작할 때 백그라운드로 로컬 모델 미리 올림 (첫 질문 10초 → 1~2초)."""
    if not use_ollama():
        return

    def _run() -> None:
        global _ollama_down
        try:
            _ollama_post("/api/generate", {"model": OLLAMA_MODEL, "keep_alive": OLLAMA_KEEP_ALIVE}, 120)
        except urllib.error.HTTPError as error:  # 모델이 안 받아져 있음 등
            log.warning("로컬 LLM(%s) 준비 실패 %s → Gemini 사용 (ollama pull %s)", OLLAMA_MODEL, error.code, OLLAMA_MODEL)
            _ollama_down = True
        except urllib.error.URLError as error:  # 연결 안 됨 = Ollama 안 켜짐
            print(f"⚠️ 로컬 LLM(Ollama) 연결 안 됨 ({error.reason}) → 이번 실행은 Gemini 로 대답 (한 번에 7~15초)")
            _ollama_down = True
        except Exception as error:  # 시간 초과 등은 잠깐 문제일 수 있어서 계속 로컬 씀
            log.warning("로컬 LLM 미리 올리기 실패 (%r), 질문할 때 다시 시도", error)

    threading.Thread(target=_run, daemon=True).start()


def _gemini_answer(user_text: str, image: bytes | None, system: str) -> str | None:
    return _generate(_contents(user_text, image), system) if GEMINI_API_KEY else None


def ask(user_text: str, context: dict, image: bytes | None = None) -> Response:
    """말(+사진 JPEG) → Response."""
    # CNN 힌트는 사진마다 바뀌어서 시스템 프롬프트 끝(사용자 말 뒤)에 붙임.
    # 시스템 프롬프트 중간에 있으면 Ollama 가 프롬프트 캐시를 못 써서 사진 질문이 4.6초 → 11초로 느려졌음
    # 냉장고 같은 바뀌는 상태도 같은 이유로 사용자 말 뒤에 붙임 (냉장고 바뀐 다음 턴이 8초 → 1~2초)
    hint = context.get("vision_hint")
    system = build_system_prompt(context, with_state=False)
    asked = f"{user_text}\n(사진 분류 모델(CNN) 판단: {hint})" if hint else user_text
    asked += "\n\n[상태]\n" + state_text({**context, "vision_hint": None}).split("\n", 1)[1]
    global last_backend
    raw = None
    last_backend = OLLAMA_MODEL
    if use_ollama():
        try:
            raw = _ollama(asked, image, system)
        except Exception as error:  # 로컬 실패해도 대화는 이어지게
            if not GEMINI_API_KEY and not _ollama_down:
                raise
            print(f"⚠️ 로컬 LLM 실패 ({error.__class__.__name__}) → Gemini 로 대답")
        if raw is not None and parse_response(raw) is FALLBACK and GEMINI_API_KEY:
            print(f"⚠️ 로컬 LLM 응답 해석 실패 → Gemini 로 다시: {raw!r}")
            raw = None
    if raw is None:
        last_backend = "Gemini"
        raw = _gemini_answer(asked, image, system)
    if raw is None:
        return Response(reply=f"(mock) {user_text}")  # 키도 로컬 LLM 도 없으면 다른 모듈 테스트용
    response = parse_response(raw)
    if response is FALLBACK:
        print(f"⚠️ LLM 응답 해석 실패: {raw!r}")  # 프롬프트 고칠 때 보기
        text = raw.strip()
        if text and not text.startswith(("{", "[", "`")):  # JSON 없이 문장만 온 경우 그대로 말함
            return Response(reply=text)
    return response
