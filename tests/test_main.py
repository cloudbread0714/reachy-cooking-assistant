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
    main.turn("냉장고에 뭐 있어?", EmotionPlayer(None))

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
