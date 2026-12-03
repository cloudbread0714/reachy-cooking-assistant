import io
import wave

import numpy as np

from voice import stt, tts


def test_to_wav_is_16k_mono():
    wav = stt.to_wav(np.zeros(1600, dtype=np.float32))
    with wave.open(io.BytesIO(wav)) as f:
        assert (f.getframerate(), f.getnchannels(), f.getnframes()) == (16000, 1, 1600)


def test_whisper_hallucination_dropped():
    assert stt.clean_text(" 시청해주셔서 감사합니다. ") == ""
    assert stt.clean_text(" 계란 몇 개 남았어? ") == "계란 몇 개 남았어?"
    assert stt.clean_text("대파, 양파, 두부.") == ""  # 힌트 따라 한 것
    assert stt.clean_text("계란") == "계란"  # 한 단어 대답은 살림
    assert stt.clean_text("타이머.") == "타이머."
    assert stt.clean_text("파") == "파"  # 힌트 안 글자라도 살림
    assert stt.clean_text("계란, 간장") == "계란, 간장"  # 추가 힌트 섞인 정상 나열은 살림


def test_low_confidence_segment_dropped():
    segments = [
        {"text": " 다음 단계 알려줘", "avg_logprob": -0.25},
        {"text": " 고기, 타이머", "avg_logprob": -1.3},
    ]
    assert stt.confident_text(segments) == " 다음 단계 알려줘"


def test_listen_uses_keyboard_without_key(monkeypatch):
    monkeypatch.setattr(stt, "GROQ_API_KEY", "")
    monkeypatch.setattr("builtins.input", lambda _: " 다음 단계 ")
    assert stt.listen() == "다음 단계"


def test_clean_for_speech():
    assert tts.clean_for_speech("**양파**를 3~5분 볶아줘 🍳") == "양파를 3에서 5분 볶아줘"
    assert tts.clean_for_speech("- 계란\n- 대파") == "계란 대파"


def test_speak_keeps_going_when_tts_fails(monkeypatch, capsys):
    def broken(_):
        raise OSError("no network")

    monkeypatch.setattr(tts, "_synthesize", broken)
    tts.speak("안녕")
    out = capsys.readouterr().out
    assert "리치: 안녕" in out and "음성 출력 오류" in out


def test_listen_uses_ptt_by_default(monkeypatch):
    called = []
    monkeypatch.setattr(stt, "GROQ_API_KEY", "dummy-key")
    monkeypatch.setattr(stt, "record_ptt", lambda: called.append("ptt") or np.zeros(160, dtype=np.float32))
    monkeypatch.setattr(stt, "record", lambda: called.append("vad") or np.zeros(160, dtype=np.float32))
    monkeypatch.setattr(stt, "transcribe", lambda _: "김치찌개 만들래")

    assert stt.listen() == "김치찌개 만들래"
    assert called == ["ptt"]


def test_listen_can_use_vad_mode(monkeypatch):
    called = []
    monkeypatch.setattr(stt, "GROQ_API_KEY", "dummy-key")
    monkeypatch.setattr(stt, "record_ptt", lambda: called.append("ptt") or np.zeros(160, dtype=np.float32))
    monkeypatch.setattr(stt, "record", lambda: called.append("vad") or np.zeros(160, dtype=np.float32))
    monkeypatch.setattr(stt, "transcribe", lambda _: "다음")

    assert stt.listen(ptt=False) == "다음"
    assert called == ["vad"]
