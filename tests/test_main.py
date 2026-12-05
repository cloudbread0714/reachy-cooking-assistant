import main
from motion.emotions import EmotionPlayer
from tools import ingredients


def test_exit_only_when_whole_sentence():
    assert main.is_exit("종료")
    assert main.is_exit("잘 가!")
    assert not main.is_exit("김치찌개 끓이는 법 잘 가르쳐 줘")
    assert main.is_exit("잘 가요.")
    assert main.is_exit("안녕히 계세요!")


def test_step_command_only_while_cooking(monkeypatch):
    from tools import cooking

    monkeypatch.setattr(cooking, "as_context", lambda: None)
    assert main.step_command("다음") is None

    monkeypatch.setattr(cooking, "as_context", lambda: {"recipe": "계란말이"})
    assert main.step_command("다음 단계!") == "next_step"
    assert main.step_command("다 했어.") == "next_step"
    assert main.step_command("뭐라고?") == "repeat_step"
    assert main.step_command("요리 그만") == "stop_cooking"
    assert main.step_command("두부 다 썼어") is None  # 재료 소진은 LLM 이 처리


def test_error_in_turn_does_not_end_conversation(monkeypatch, capsys):
    def broken_load():
        raise ValueError("ingredients.json 깨짐")

    monkeypatch.setattr(ingredients, "load", broken_load)
    main.turn("냉장고 정리 좀 해볼까?", EmotionPlayer(None))

    out = capsys.readouterr().out
    assert "[confused]" in out and "다시 말해줄래" in out


def test_servings_answer_starts_cooking(monkeypatch):
    from tools import cooking
    cooking._reset()
    cooking._pending.update(recipe="계란국", steps=["냄비에 물 세 컵을 끓여줘.", "계란을 풀어줘."])
    assert main.servings_answer("음 뭐였지") == ("curious", "계란국 몇 인분 만들지 말해줘! 예를 들면 2인분.")
    emotion, say = main.servings_answer("4인분")
    assert "물 여섯 컵" in say and cooking.as_context()["recipe"] == "계란국"
    cooking._reset()


def test_servings_answer_cancel():
    from tools import cooking
    cooking._reset()
    cooking._pending.update(recipe="계란국", steps=["끓여줘."])
    assert "다음에" in main.servings_answer("아니 안 할래")[1] and cooking.awaiting_servings() is None


def test_quick_action_routes_fixed_phrases():
    from tools import cooking
    cooking._reset()
    assert main.quick_action("소비기한 임박한 거 알려줘").name == "check_expiry"
    assert main.quick_action("냉장고에 뭐 있어?").name == "list_ingredients"
    assert main.quick_action("지금 재료로 뭐 만들 수 있어?").name == "recommend_recipe"
    assert main.quick_action("두부 다 썼어").params == {"name": "두부"}
    assert main.quick_action("매운 거 뭐 만들 수 있어?") is None  # 조건 있는 추천은 LLM
    assert main.quick_action("계란 소비기한 언제까지야?") is None
    assert main.quick_action("나 매운 건 별로야").params == {"dislike": "매운 음식"}
    assert main.quick_action("두부는 좋아해").params == {"like": "두부"}
    assert main.quick_action("해장할 만한 거 있어?").params == {"query": "해장할 만한 거 있어"}


def test_missing_recipe_start_refuses_without_llm(tmp_path, monkeypatch):
    monkeypatch.setattr(ingredients, "INGREDIENTS_PATH", tmp_path / "i.json")
    ingredients._save([{"name": "두부", "expiry": "2099-12-31"}])
    assert main.missing_recipe_start("연어 스테이크 만들래") == "연어 스테이크"
    ingredients._save([{"name": "연어", "expiry": "2099-12-31"}])
    assert main.missing_recipe_start("연어 스테이크 만들래") is None  # 재료 있으면 LLM 이 단계 만듦


def test_parse_date():
    from datetime import date
    today = date(2026, 12, 5)
    assert main.parse_date("내년 3월 31일까지야", today) == date(2027, 3, 31)
    assert main.parse_date("12월 20일", today) == date(2026, 12, 20)
    assert main.parse_date("3월 2일", today) == date(2027, 3, 2)  # 지난 달이면 내년
    assert main.parse_date("20일까지", today) == date(2026, 12, 20)
    assert main.parse_date("1일까지", today) == date(2027, 1, 1)
    assert main.parse_date("내일", today) == date(2026, 12, 6)
    assert main.parse_date("일주일 뒤", today) == date(2026, 12, 12)
    assert main.parse_date("몰라", today) is None


def test_expiry_answer_fills_date(tmp_path, monkeypatch):
    monkeypatch.setattr(ingredients, "INGREDIENTS_PATH", tmp_path / "i.json")
    ingredients._save([{"name": "국간장", "expiry": None}])
    monkeypatch.setattr(main, "_expiry_for", "국간장")
    emotion, say = main.expiry_answer("내년 3월 31일까지야")
    assert ingredients.load() == [{"name": "국간장", "expiry": f"{main.date.today().year + 1}-03-31"}]
    assert main.expiry_answer("내년 3월 31일까지야") is None  # 한 번만
