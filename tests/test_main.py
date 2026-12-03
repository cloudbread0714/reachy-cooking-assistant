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
