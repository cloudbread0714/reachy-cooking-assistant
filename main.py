"""실행 파일. (통합: 강유진)

    uv run main.py              # 시뮬레이터 연결 (데몬 먼저)
    uv run main.py --no-robot   # 시뮬레이터 없이

흐름: 듣기 → (사진) → LLM → action → 동작 + 말하기
"""

import argparse
import re
from datetime import date

from core import llm
from core.schema import Action
from robot.connection import connect
from motion.emotions import EmotionPlayer
from rag import embedding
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


def build_context() -> dict:
    return {
        "today": date.today().isoformat(),
        "ingredients": ingredients.load(),
        "cooking": cooking.as_context(),
        "preferences": preferences.load_preferences(),
    }


NO_CAMERA = ("confused", "카메라가 안 보여. 연결돼 있는지 확인해줄래?")


def respond(user_text: str) -> tuple[str, str]:
    """한 턴 처리 → (emotion, say)."""
    step = step_command(user_text)
    if step:
        result = dispatch(Action(name=step))
        return result.emotion or "nod", result.say or ""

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
    response = llm.ask(user_text, context, image)
    result = dispatch(response.action)
    return result.emotion or response.emotion, result.say or response.reply


def turn(user_text: str, motion: EmotionPlayer) -> None:
    try:
        emotion, say = respond(user_text)
    except Exception as error:  # 한 턴 오류로 대화 안 끝나게
        print(f"⚠️ 처리 중 오류: {error!r}")
        emotion, say = "confused", "미안, 문제가 생겼어. 다시 말해줄래?"
    llm.remember(user_text, say)

    motion.play(emotion)  # 말하면서 움직임
    speak(say)
    motion.wait()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-robot", action="store_true", help="시뮬레이터 없이 실행")
    parser.add_argument("--no-ptt", action="store_true", help="스페이스바 대신 자동 음성 감지로 실행")
    args = parser.parse_args()

    embedding.warm_up()  # 의미 검색 모델·벡터 DB 미리 로딩 (백그라운드)
    classifier.warm_up()  # 재료 분류 CNN 미리 로딩 (모델 있을 때만)
    if not prepare_camera():
        print("⚠️ 카메라를 못 찾음. 사진 질문에는 카메라 확인 안내만 함 (.env 의 CAMERA_INDEX 확인)")

    with connect(use_robot=not args.no_robot) as mini:
        motion = EmotionPlayer(mini)
        motion.play("happy")
        speak("안녕! 오늘은 뭘 도와줄까?")
        motion.wait()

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
