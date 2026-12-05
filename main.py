"""실행 파일. (통합: 강유진)

    uv run main.py              # 시뮬레이터 연결 (데몬 먼저)
    uv run main.py --no-robot   # 시뮬레이터 없이

흐름: 듣기 → (사진) → LLM → action → 동작 + 말하기
"""

import argparse
import re
import time
from dataclasses import replace
from datetime import date

from core import llm
from core.schema import Action, Response
from robot.connection import connect
from motion.emotions import EmotionPlayer
from rag import embedding, search
from tools import cooking, ingredients, preferences
from tools.dispatcher import dispatch
from vision import classifier
from vision.camera import capture_best_frame, needs_vision, prepare_camera
from voice.stt import listen
from voice.tts import speak

# 공백·문장부호 뺀 형태로 비교 (Whisper 가 "잘가.", "잘 가요!" 처럼 다르게 받아씀)
EXIT_WORDS = ("종료", "잘가", "잘가요", "잘있어", "리치잘가", "끝내자", "그만끝내자", "안녕히계세요", "바이바이")

# 요리 중 단계 명령은 LLM 안 거치고 바로 처리 (빠르고 오인식 없음)
STEP_COMMANDS = {
    "next_step": ("다음", "다음단계", "다음거", "다음꺼", "넘어가", "넘어가자", "다했어", "다됐어", "됐어", "했어"),
    "prev_step": ("이전", "이전단계", "전단계", "아까뭐였지", "뒤로"),
    "repeat_step": ("다시", "다시말해줘", "다시한번", "뭐라고", "한번더"),
    "stop_cooking": ("그만", "그만할래", "요리그만", "그만하자", "중단", "멈춰"),
}


def _compact(user_text: str) -> str:
    return re.sub(r"[\s.,!?~]", "", user_text)


def is_exit(user_text: str) -> bool:
    """문장 전체가 종료 명령일 때만 True. ("잘 가르쳐 줘"는 종료 아님)"""
    return _compact(user_text) in EXIT_WORDS


def step_command(user_text: str) -> str | None:
    """요리 중이고 문장 전체가 단계 명령이면 action 이름."""
    if cooking.as_context() is None:
        return None
    text = _compact(user_text)
    for name, words in STEP_COMMANDS.items():
        if text in words:
            return name
    return None


START_WORDS = ("만들어줘", "만들래", "만들자", "만들어볼래", "만들고싶어", "해줘", "할래", "하자", "요리하자", "해먹자", "해먹을래", "시작")


def known_recipe_start(user_text: str) -> str | None:
    """"두부조림 만들어줘"처럼 레시피 목록에 있는 요리를 하자고 하면 그 이름 (LLM 안 거침).

    로컬 LLM 이 목록에 있는 요리도 단계를 길게 지어내느라 15~25초 걸리고 서버 오류도 나서,
    이름이 정확히 들어 있으면 코드가 바로 start_cooking. "만들 수 있어?" 같은 질문은 LLM 에 맡김
    """
    if cooking.as_context() is not None:
        return None
    text = _compact(user_text)
    if not text.endswith(START_WORDS) or "수있" in text:
        return None
    names = sorted((r["name"] for r in search.load_recipes()), key=len, reverse=True)
    return next((n for n in names if _compact(n) in text), None)


def build_context() -> dict:
    return {
        "today": date.today().isoformat(),
        "ingredients": ingredients.load(),
        "cooking": cooking.as_context(),
        "preferences": preferences.load_preferences(),
    }


NO_CAMERA = ("confused", "카메라가 안 보여. 연결돼 있는지 확인해줄래?")
CANCEL_WORDS = ("그만", "취소", "안할래", "안해", "다음에", "아니", "됐어")
ANY_AMOUNT = ("몰라", "아무거나", "알아서", "대충")


def servings_answer(user_text: str) -> tuple[str, str] | None:
    """"몇 인분 만들 거야?" 물어본 뒤의 대답 처리 (LLM 안 거침). 기다리는 중 아니면 None."""
    recipe = cooking.awaiting_servings()
    if recipe is None:
        return None
    n = cooking.parse_servings(user_text)
    text = _compact(user_text)
    if n is None and any(w in text for w in ANY_AMOUNT):
        n = cooking.BASE_SERVINGS
    if n is not None:
        result = cooking.set_servings({"servings": n})
        return result.emotion or "excited", result.say or ""
    if any(w in text for w in CANCEL_WORDS):
        result = cooking.cancel_servings()
        return result.emotion or "nod", result.say or ""
    return "curious", f"{recipe} 몇 인분 만들지 말해줘! 예를 들면 2인분."


def respond(user_text: str) -> tuple[str, str]:
    """한 턴 처리 → (emotion, say)."""
    answered = servings_answer(user_text)
    if answered:
        return answered
    step = step_command(user_text)
    if step:
        result = dispatch(Action(name=step))
        return result.emotion or "nod", result.say or ""
    recipe = known_recipe_start(user_text)
    if recipe:
        result = dispatch(Action(name="start_cooking", params={"recipe": recipe}))
        return result.emotion or "excited", result.say or ""

    image = None
    if needs_vision(user_text):
        image = capture_best_frame()
        if image is None:  # 사진 없이 LLM 에 물으면 지어내니까 여기서 멈춤
            return NO_CAMERA
    context = build_context()
    if image:
        context["vision_hint"] = classifier.hint(image)  # 학습한 CNN 판단 (참고용, 없으면 None)
        if context["vision_hint"]:
            print(f"   [CNN] {context['vision_hint']}")
    response = drop_unasked_register(user_text, llm.ask(user_text, context, image))
    result = dispatch(response.action)
    return result.emotion or response.emotion, result.say or response.reply


ASK_WORDS = ("뭐야", "뭐지", "뭔지", "뭘까", "뭐게", "무슨", "무엇")
REGISTER_WORDS = ("등록", "넣어", "추가", "저장", "샀", "사왔", "받았", "기억해")


def drop_unasked_register(user_text: str, response: Response) -> Response:
    """"이거 뭐야?"처럼 묻기만 했는데 LLM 이 재료를 등록하면 그 action 은 버림.

    로컬 LLM(gemma3:4b) 측정에서 사진 질문 2개 모두 묻기만 했는데 등록해 버림. 프롬프트 규칙에 더해 코드로 한 번 더 막음
    """
    action = response.action
    if (action and action.name == "add_ingredient"
            and any(w in user_text for w in ASK_WORDS) and not any(w in user_text for w in REGISTER_WORDS)):
        return replace(response, action=None)
    return response


def turn(user_text: str, motion: EmotionPlayer) -> None:
    start = time.monotonic()
    llm.last_backend = None
    try:
        emotion, say = respond(user_text)
    except Exception as error:  # 한 턴 오류로 대화 안 끝나게
        print(f"⚠️ 처리 중 오류: {error!r}")
        emotion, say = "confused", "미안, 문제가 생겼어. 다시 말해줄래?"
    llm.remember(user_text, say)

    thought = time.monotonic() - start
    motion.play(emotion)  # 말하면서 움직임
    speak(say)
    spoke = time.monotonic() - start - thought
    motion.wait()
    # 어디서 느린지 시연 중에도 바로 보이게
    model = f" ({llm.last_backend})" if llm.last_backend else " (LLM 안 씀)"
    print(f"(걸린 시간: 생각 {thought:.1f}초{model}, 말하기 {spoke:.1f}초, 모션 마무리 {time.monotonic() - start - thought - spoke:.1f}초)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-robot", action="store_true", help="시뮬레이터 없이 실행")
    parser.add_argument("--no-ptt", action="store_true", help="스페이스바 대신 자동 음성 감지로 실행")
    args = parser.parse_args()

    if not prepare_camera():
        print("⚠️ 카메라를 못 찾음. 사진 질문에는 카메라 확인 안내만 함 (.env 의 CAMERA_INDEX 확인)")

    with connect(use_robot=not args.no_robot) as mini:
        motion = EmotionPlayer(mini)
        motion.play("happy")
        speak("안녕! 오늘은 뭘 도와줄까?")
        motion.wait()
        # 무거운 모델 로딩은 인사 끝난 뒤에. 같이 하면 CPU 를 뺏겨서 인사 소리가 끊기고 모션이 시간 초과남
        embedding.warm_up()  # 의미 검색 모델·벡터 DB 미리 로딩 (백그라운드)
        classifier.warm_up()  # 재료 분류 CNN 미리 로딩 (모델 있을 때만)
        llm.warm_up()  # 로컬 LLM(Ollama) 미리 올림 (첫 질문 10초 → 1~2초)

        while True:
            try:
                user_text = listen(ptt=not args.no_ptt)
            except (KeyboardInterrupt, EOFError):
                break
            if not user_text:
                continue
            if is_exit(user_text):
                motion.play("sad")
                speak("벌써 가? 아쉽다. 오늘 같이 해서 재밌었어, 다음에 또 보자!")
                motion.wait()
                break
            turn(user_text, motion)


if __name__ == "__main__":
    main()
