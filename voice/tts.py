"""텍스트 → 음성. (담당: 강준형)

edge-tts 로 mp3 생성 → pygame 으로 PC 스피커 재생. 실패하면 글자만 출력.
"""

import asyncio
import io
import os
import re
import time

from core.config import TTS_PITCH, TTS_VOICE

RATE = "+12%"  # 요리 중엔 조금 빠른 게 덜 답답함
WAKE_SEC = 0.3  # 재생 전 무음. 그래도 앞이 잘리면 늘리기

# 읽으면 이상한 것들: 이모지, 마크다운 기호
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")
_MARKDOWN = re.compile(r"[*#`_>|]")


def clean_for_speech(text: str) -> str:
    text = _EMOJI.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)  # 목록 기호
    text = re.sub(r"(\d)\s*~\s*(\d)", r"\1에서 \2", text)  # 3~5분 → 3에서 5분
    text = text.replace("~", "")  # "물결" 로 안 읽게
    return re.sub(r"\s+", " ", text).strip()


async def _synthesize(text: str) -> bytes:
    import edge_tts

    audio = bytearray()
    async for chunk in edge_tts.Communicate(text, TTS_VOICE, rate=RATE, pitch=TTS_PITCH).stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    return bytes(audio)


def _play(mp3: bytes) -> None:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # 시작 광고 문구 숨김
    import pygame

    if not pygame.mixer.get_init():
        pygame.mixer.init()
    # 블루투스 스피커는 깨어나는 동안 앞부분이 잘려서 무음 먼저 재생
    freq, size, channels = pygame.mixer.get_init()
    silence = pygame.mixer.Sound(buffer=bytes(int(freq * WAKE_SEC) * abs(size) // 8 * channels))
    silence.play()
    time.sleep(WAKE_SEC)
    pygame.mixer.music.load(io.BytesIO(mp3), "mp3")
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        time.sleep(0.05)
    pygame.mixer.music.unload()


def speak(text: str) -> None:
    """다 말할 때까지 대기."""
    print(f"리치: {text}")
    speech = clean_for_speech(text)
    if not speech:
        return
    try:
        _play(asyncio.run(_synthesize(speech)))
    except Exception as error:  # 인터넷·스피커 문제여도 대화는 계속
        print(f"⚠️ 음성 출력 오류: {error!r}")
