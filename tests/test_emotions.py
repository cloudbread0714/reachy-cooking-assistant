"""motion.emotions 모듈 단위 테스트."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

from core.schema import EMOTIONS
from motion.emotions import EmotionPlayer, normalize_emotion


def test_normalize_emotion_valid_and_fallback() -> None:
    for emotion in EMOTIONS:
        assert normalize_emotion(emotion) == emotion

    assert normalize_emotion("  HAPPY ") == "happy"
    assert normalize_emotion("unknown_emotion") == "nod"
    assert normalize_emotion("") == "nod"
    assert normalize_emotion(None) == "nod"


def test_no_robot_mode_prints_and_returns_immediately(capsys) -> None:
    player = EmotionPlayer(mini=None)
    player.play("excited")
    player.wait()

    captured = capsys.readouterr()
    assert "[excited]" in captured.out



def test_play_is_non_blocking_and_waits_completion() -> None:
    mock_mini = MagicMock()

    def slow_goto_target(*args, **kwargs) -> None:
        time.sleep(0.05)

    mock_mini.goto_target.side_effect = slow_goto_target
    player = EmotionPlayer(mini=mock_mini)

    start = time.monotonic()
    player.play("nod")
    elapsed_play = time.monotonic() - start

    # play()는 즉시 리턴해야 함
    assert elapsed_play < 0.05

    player.wait()
    # nod 3프레임 + 중립 복귀 1프레임 = 총 4회 호출
    assert mock_mini.goto_target.call_count == 4


def test_all_emotions_execute_with_neutral_return() -> None:
    mock_mini = MagicMock()
    player = EmotionPlayer(mini=mock_mini)

    for emotion in EMOTIONS:
        mock_mini.goto_target.reset_mock()
        player.play(emotion)
        player.wait()
        assert mock_mini.goto_target.call_count >= 2
