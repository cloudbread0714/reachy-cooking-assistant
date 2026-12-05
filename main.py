"""실행 파일. (통합: 강유진)

    uv run main.py              # 시뮬레이터 연결 (데몬 먼저)
    uv run main.py --no-robot   # 시뮬레이터 없이

흐름: 듣기 → (사진) → LLM → action → 동작 + 말하기
"""

import argparse
import re
import time
from dataclasses import replace
from datetime import date, timedelta

from core import llm
from core.schema import Action, Response
from robot.connection import connect
from motion.emotions import EmotionPlayer
from rag import embedding, search
from tools import cooking, ingredients, preferences
from vision.names import known_names, normalize_ingredient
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


# 자주 하는 말은 LLM 안 거치고 바로 action. 로컬 LLM 이 action 대신 직접 대답하면서 날짜를 틀리거나 9~12초 걸려서
EXPIRY_WORDS = ("임박", "곧상하", "상할거", "상하는거", "먼저써야")
LIST_WORDS = ("냉장고에뭐", "뭐있어냉장고", "재료뭐있", "가진재료알려", "냉장고보여")
RECOMMEND_FILLER = ("지금", "냉장고", "있는", "가진", "재료로", "재료로는", "요리", "음식", "나")
RECOMMEND_CORE = ("뭐만들수있어", "뭐만들수있을까", "뭐만들까", "뭐해먹을수있어", "뭐해먹을까", "뭐해먹지", "추천해줘", "뭐먹을까")
QUERY_ENDS = ("만한거있어", "만한거추천해줘", "만한거뭐있어", "거추천해줘", "거먹고싶어", "거뭐있어")
DISLIKE = re.compile(r"^(?:나는?|난)?\s*(.+?)\s*(?:별로야|별로|싫어|싫어해|못\s?먹어|안\s?좋아해)[.!~]*$")
LIKE = re.compile(r"^(?:나는?|난)?\s*(.+?)\s*(?:좋아해|좋아하거든)[.!~]*$")  # "그거 좋아" 같은 대답은 취향 아님
NOT_TASTE = ("그거", "이거", "저거", "그것", "다음", "거", "것")


def _strip_particle(word: str) -> str:
    """끝 조사 떼기. 받침 보고 떼서 "오이" 의 "이" 는 안 뗌."""
    if len(word) < 2:
        return word
    last, before = word[-1], word[-2]
    batchim = "가" <= before <= "힣" and (ord(before) - ord("가")) % 28 != 0
    if (batchim and last in "은이을") or (not batchim and last in "는가를"):
        return word[:-1].strip()
    return word
USED_UP = re.compile(r"^(.+?)(?:을|를|은|는|이|가)?(?:다|전부|이제)?(?:썼어|먹었어|떨어졌어|없어졌어)$")


def quick_action(user_text: str) -> Action | None:
    if cooking.as_context() is not None:
        return None
    text = _compact(user_text)
    if any(w in text for w in EXPIRY_WORDS):
        return Action(name="check_expiry")
    if any(w in text for w in LIST_WORDS):
        return Action(name="list_ingredients")
    core = text
    for filler in RECOMMEND_FILLER:
        core = core.replace(filler, "")
    if core in RECOMMEND_CORE:
        return Action(name="recommend_recipe")
    if text.endswith(QUERY_ENDS):  # "해장할 만한 거 있어?" → 레시피 의미 검색
        return Action(name="recommend_recipe", params={"query": user_text.strip(" ?!.")})
    for pattern, key in ((DISLIKE, "dislike"), (LIKE, "like")):
        if m := pattern.match(user_text.strip()):
            # "매운 거" 로 두면 "매운 거은 빼고" 처럼 조사가 어색해서 "매운 음식" 으로
            term = re.sub(r"\s*(건|게|거)$", " 음식", _strip_particle(m.group(1).strip())).strip()
            if 0 < len(term) <= 10 and not term.startswith(NOT_TASTE):
                return Action(name="set_preference", params={key: term})
    m = USED_UP.match(text)
    if m and normalize_ingredient(m.group(1)) in known_names():
        return Action(name="remove_ingredient", params={"name": m.group(1)})
    return None


def missing_recipe_start(user_text: str) -> str | None:
    """"연어 스테이크 만들래"처럼 목록에 없는 요리인데 주재료가 없으면 그 이름 (LLM 없이 바로 거절).

    로컬 LLM 이 이걸 받으면 "}`)}`" 같은 글자를 섞어 말한 적이 있음. 재료가 있으면 LLM 이 단계를 만들도록 None
    """
    if cooking.as_context() is not None or cooking.awaiting_servings() is not None:
        return None
    if "수있" in _compact(user_text) or not _compact(user_text).endswith(START_WORDS):
        return None
    name = re.sub(r"\s*(을|를)?\s*(" + "|".join(START_WORDS) + r"|만들어|만들고 싶어|해 먹자)[\s.!?~]*$", "", user_text).strip()
    name = re.sub(r"(을|를)$", "", name).strip()
    required = cooking._guess_required(name)
    if not name or not required or not cooking._check_missing_ingredients(required):
        return None
    return name


_expiry_for: str | None = None  # "소비기한은 언제까지야?" 물어본 재료


def parse_date(user_text: str, today: date | None = None) -> date | None:
    """"내년 3월 31일까지야", "12월 20일", "20일까지", "내일", "일주일 뒤" → 날짜. 못 찾으면 None."""
    today = today or date.today()
    text = _compact(user_text)
    if "모레" in text:
        return today + timedelta(days=2)
    if "내일" in text:
        return today + timedelta(days=1)
    if m := re.search(r"(\d+)일(뒤|후)", text):
        return today + timedelta(days=int(m.group(1)))
    if m := re.search(r"(일|한|\d+)주일?(뒤|후)", text):
        return today + timedelta(weeks=1 if m.group(1) in ("일", "한") else int(m.group(1)))
    m = re.search(r"(?:(\d{4})년|(내년|올해))?(?:(\d{1,2})월)?(\d{1,2})일", text)
    if not m:
        return None
    year_text, rel, month, day = m.groups()
    month = int(month) if month else today.month
    year = int(year_text) if year_text else today.year + (1 if rel == "내년" else 0)
    try:
        found = date(year, month, int(day))
    except ValueError:
        return None
    if not year_text and not rel and found < today:  # 지난 날짜면 다음 달/내년 걸로
        try:
            found = date(year + 1, month, found.day) if m.group(3) else date(
                year + (month == 12), month % 12 + 1, found.day)
        except ValueError:
            return None
    return found


def expiry_answer(user_text: str) -> tuple[str, str] | None:
    """소비기한 물어본 다음 턴에 날짜를 말하면 코드가 바로 저장 (LLM 이 날짜를 무시한 적 있음)."""
    global _expiry_for
    name, _expiry_for = _expiry_for, None
    found = parse_date(user_text) if name else None
    if found is None:
        return None
    result = dispatch(Action(name="add_ingredient", params={"name": name, "expiry": found.isoformat()}))
    return result.emotion or "nod", result.say or ""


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
    answered = expiry_answer(user_text) or servings_answer(user_text)
    if answered:
        return answered
    step = step_command(user_text)
    if step:
        result = dispatch(Action(name=step))
        return result.emotion or "nod", result.say or ""
    recipe = known_recipe_start(user_text) or missing_recipe_start(user_text)
    if recipe:
        result = dispatch(Action(name="start_cooking", params={"recipe": recipe}))
        return result.emotion or "excited", result.say or ""
    quick = quick_action(user_text)
    if quick:
        result = dispatch(quick)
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
    response = drop_unasked_register(user_text, llm.ask(user_text, context, image))
    result = dispatch(response.action)
    action = response.action
    if action and action.name == "add_ingredient" and not action.params.get("expiry") and "언제까지" in (result.say or ""):
        global _expiry_for
        _expiry_for = normalize_ingredient(action.params["name"])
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
