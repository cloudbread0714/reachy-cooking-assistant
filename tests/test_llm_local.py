"""로컬 LLM(Ollama) 연결, Gemini 로 넘어가기, 로컬 모델 실수 막기 테스트. 실제 서버는 안 부름."""

from __future__ import annotations

import json
import urllib.error

import pytest

import main
from core import llm
from core.schema import Action, Response, parse_response

CTX = {"today": "2026-12-05", "ingredients": [], "cooking": None, "preferences": {}}


@pytest.fixture(autouse=True)
def _local(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(llm, "LLM_BACKEND", "ollama")
    monkeypatch.setattr(llm, "_ollama_down", False)
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "test-key")
    llm.clear_history()
    yield
    llm.clear_history()


def _ollama_reply(content: str, seen: list | None = None):
    def post(path, body, timeout):
        if seen is not None:
            seen.append(body)
        return {"message": {"content": content}}
    return post


def test_ask_uses_local_model(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list = []
    monkeypatch.setattr(llm, "_ollama_post", _ollama_reply('{"reply": "오 대파네!", "emotion": "happy"}', seen))
    monkeypatch.setattr(llm, "_generate", lambda *a: pytest.fail("로컬이 되면 Gemini 안 부름"))
    llm.remember("안녕", "안녕!")
    res = llm.ask("이거 뭐야?", CTX, b"jpg")
    assert res.reply == "오 대파네!"
    msgs = seen[0]["messages"]
    assert seen[0]["format"] == "json"
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[-1]["images"]  # 사진은 base64 로 같이 감


def test_falls_back_to_gemini_when_ollama_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*a):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr(llm, "_ollama_post", refused)
    monkeypatch.setattr(llm, "_generate", lambda contents, system: '{"reply": "제미나이야"}')
    assert llm.ask("안녕", CTX).reply == "제미나이야"
    assert not llm.use_ollama()  # 다음 턴부터는 바로 Gemini


def test_retries_once_on_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def flaky(path, body, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 500, "err", {}, None)
        return {"message": {"content": '{"reply": "됐다"}'}}
    monkeypatch.setattr(llm, "_ollama_post", flaky)
    assert llm.ask("안녕", CTX).reply == "됐다"
    assert len(calls) == 2


def test_bad_local_json_goes_to_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "_ollama_post", _ollama_reply("음... 글쎄"))
    monkeypatch.setattr(llm, "_generate", lambda contents, system: '{"reply": "다시 물어봤어"}')
    assert llm.ask("안녕", CTX).reply == "다시 물어봤어"


def test_mock_without_key_and_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "")
    monkeypatch.setattr(llm, "_ollama_down", True)
    assert llm.ask("안녕", CTX).reply == "(mock) 안녕"


def test_gemini_backend_skips_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "LLM_BACKEND", "gemini")
    monkeypatch.setattr(llm, "_ollama_post", lambda *a: pytest.fail("gemini 설정이면 로컬 안 부름"))
    monkeypatch.setattr(llm, "_generate", lambda contents, system: '{"reply": "응"}')
    assert llm.ask("안녕", CTX).reply == "응"


def test_emoji_removed_from_reply() -> None:
    res = parse_response(json.dumps({"reply": "천만에! 😊 또 불러줘 🍳"}, ensure_ascii=False))
    assert res.reply == "천만에! 또 불러줘"


def test_emoji_only_reply_is_fallback() -> None:
    assert parse_response('{"reply": "😊"}').emotion == "confused"


def _add(name: str = "대파") -> Response:
    return Response(reply="오 대파네!", action=Action(name="add_ingredient", params={"name": name, "expiry": None}))


def test_question_does_not_register() -> None:
    assert main.drop_unasked_register("이거 뭐야?", _add()).action is None


def test_register_request_keeps_action() -> None:
    assert main.drop_unasked_register("이거 뭐야? 등록해줘", _add()).action is not None
    assert main.drop_unasked_register("이거 등록해줘", _add()).action is not None
    assert main.drop_unasked_register("우유 샀어", _add("우유")).action is not None


def test_known_recipe_starts_without_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.cooking, "as_context", lambda: None)
    assert main.known_recipe_start("두부조림 만들어줘") == "두부조림"
    assert main.known_recipe_start("계란국을 만들고 싶어") == "계란국"
    assert main.known_recipe_start("김치찌개 할래") == "김치찌개"  # "김치"보다 긴 이름 먼저
    assert main.known_recipe_start("알리오올리오 만들자") == "알리오 올리오"
    assert main.known_recipe_start("두부조림 만들 수 있어?") is None  # 질문은 LLM
    assert main.known_recipe_start("마라샹궈 만들어줘") is None  # 목록에 없으면 LLM 이 단계 만듦


def test_known_recipe_start_skipped_while_cooking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.cooking, "as_context", lambda: {"recipe": "라면"})
    assert main.known_recipe_start("두부조림 만들어줘") is None


def test_cnn_hint_goes_after_user_text(monkeypatch: pytest.MonkeyPatch) -> None:
    # 힌트가 시스템 프롬프트에 있으면 사진마다 프롬프트 캐시가 깨져서 느려짐
    seen: list = []
    monkeypatch.setattr(llm, "_ollama_post", _ollama_reply('{"reply": "오 대파네!"}', seen))
    llm.ask("이거 뭐야?", {**CTX, "vision_hint": "대파 93%"}, b"jpg")
    system, last = seen[0]["messages"][0]["content"], seen[0]["messages"][-1]["content"]
    assert "대파 93%" not in system
    assert last.startswith("이거 뭐야?\n(사진 분류 모델(CNN) 판단: 대파 93%)\n\n[상태]")
    # 냉장고가 바뀌어도 시스템 프롬프트는 같아야 캐시 재사용
    changed = {**CTX, "ingredients": [{"name": "우유", "expiry": None}]}
    assert system == llm.build_system_prompt(changed, with_state=False)
