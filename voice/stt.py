"""음성 → 텍스트. (담당: 강준형, Push-to-Talk: 김민석)

PC 마이크로 녹음 → Groq Whisper. GROQ_API_KEY 없으면 키보드 입력.
"""

import io
import os
import sys
import time
import wave
from collections import deque

import numpy as np

from core.config import GROQ_API_KEY

MODEL = "whisper-large-v3"  # turbo 보다 정확, Groq 에선 속도 거의 같음 (측정 0.4초)
SAMPLE_RATE = 16000       # Whisper 기본
BLOCK_SEC = 0.1           # 이 단위로 소리 크기 확인
CALIBRATE_SEC = 0.5       # 시작할 때 주변 소음 측정
START_FACTOR = 3.0        # 주변 소음의 몇 배면 말 시작으로 봄
MIN_THRESHOLD = 0.01      # 너무 조용한 방에서 숨소리에 반응 안 하게
PRE_ROLL_SEC = 0.3        # 말 시작 감지 전 소리도 붙임 ("ㄱ" 같은 작은 첫소리 잘림 방지)
SILENCE_SEC = 1.1         # 이만큼 조용하면 말 끝. 0.8 이면 "일단은... 집에" 처럼 생각하며 쉴 때 잘림
WAIT_SEC = 10.0           # 말 시작 기다리는 최대 시간
MAX_PHRASE_SEC = 15.0     # 한 문장 최대 길이
PTT_RELEASE_SEC = 0.65    # 스페이스바 해제 감지 여유 (macOS 키 반복 초기 지연 + 끝음 잘림 방지)
MIN_LOGPROB = -0.9        # 측정: 말 -0.1~-0.3, 잡음 -1.15 이하. 사람 목소리 인식 안 되면 낮추기

# 요리 단어 힌트. 문장으로 주면 조용할 때 그 문장을 그대로 따라 해서 단어만 줌
BASE_HINTS = (
    "리치, 대파, 양파, 마늘, 두부, 계란, 애호박, 감자, 당근, 청양고추, 돼지고기, 스팸, 우유, "
    "김치찌개, 된장찌개, 계란말이, 파스타, 소비기한, 유통기한, 레시피, 타이머"
)
# 시연용 추가 단어. 인식만 돕고 "힌트 따라 하기" 판정엔 안 씀 ("계란, 간장" 같은 정상 나열 살림)
EXTRA_HINTS = "간장, 연어 스테이크, 프렌치토스트, 두부조림, 임박, 등록"
PROMPT = f"{BASE_HINTS}, {EXTRA_HINTS}"
HINT_WORDS = set(BASE_HINTS.split(", "))

# 무음·잡음일 때 Whisper 가 지어내는 문장
HALLUCINATIONS = (
    "시청해주셔서 감사합니다",
    "구독과 좋아요",
    "MBC 뉴스",
    "자막 제공",
)


def to_wav(samples: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    """float32 [-1, 1] → 16bit mono wav."""
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return buf.getvalue()


def clean_text(text: str) -> str:
    """앞뒤 공백 제거, 지어낸 문장이면 빈 문자열."""
    text = text.strip()
    if any(h in text for h in HALLUCINATIONS) and len(text) < 20:
        return ""
    # 힌트를 따라 한 것: 힌트 단어만 2개 이상 나열. "계란" 처럼 한 단어 대답은 살림
    words = [w.strip(" .") for w in text.split(",") if w.strip(" .")]
    if len(words) >= 2 and all(w in HINT_WORDS for w in words):
        return ""
    return text


def _rms(block: np.ndarray) -> float:
    return float(np.sqrt(np.mean(block**2)))


def record() -> np.ndarray | None:
    """말 시작 기다렸다가 끝날 때까지 녹음 (자동 음성 감지). 아무 말 없으면 None."""
    import sounddevice as sd

    block = int(SAMPLE_RATE * BLOCK_SEC)
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block) as stream:
        noise = [_rms(stream.read(block)[0][:, 0]) for _ in range(int(CALIBRATE_SEC / BLOCK_SEC))]
        threshold = max(np.mean(noise) * START_FACTOR, MIN_THRESHOLD)

        print("🎤 듣는 중...")
        chunks: list[np.ndarray] = []
        before: deque[np.ndarray] = deque(maxlen=int(PRE_ROLL_SEC / BLOCK_SEC))
        waited = spoken = silent = 0.0
        while True:
            data = stream.read(block)[0][:, 0]
            loud = _rms(data) > threshold
            if not chunks:
                if loud:
                    chunks.extend(before)  # 작게 시작하는 첫소리 살리기
                    chunks.append(data)
                    spoken = BLOCK_SEC
                else:
                    before.append(data)
                    waited += BLOCK_SEC
                    if waited >= WAIT_SEC:
                        return None
                continue
            chunks.append(data)
            spoken += BLOCK_SEC
            silent = 0.0 if loud else silent + BLOCK_SEC
            if silent >= SILENCE_SEC or spoken >= MAX_PHRASE_SEC:
                break
    return np.concatenate(chunks)


def record_ptt() -> np.ndarray | None:
    """스페이스바를 누르고 있는 동안만 녹음. 떼면 녹음 종료 후 오디오 반환."""
    import select
    import sounddevice as sd
    import termios
    import tty

    if not sys.stdin.isatty():
        return record()

    fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(fd)
    block = int(SAMPLE_RATE * BLOCK_SEC)
    chunks: list[np.ndarray] = []

    try:
        tty.setcbreak(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        print("␣ [스페이스바를 누르고 말하세요 | 떼면 인식] (종료: Ctrl+C)")

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block) as stream:
            while True:
                stream.read(block)
                rlist, _, _ = select.select([fd], [], [], 0.0)
                if rlist:
                    ch = os.read(fd, 32)
                    if b"\x03" in ch:
                        raise KeyboardInterrupt
                    if b" " in ch:
                        break

            print("🔴 녹음 중... (스페이스바에서 손을 떼면 전송)")
            last_space_time = time.monotonic()
            recorded_sec = 0.0

            while True:
                data = stream.read(block)[0][:, 0]
                chunks.append(data)
                recorded_sec += BLOCK_SEC

                rlist, _, _ = select.select([fd], [], [], 0.0)
                if rlist:
                    ch = os.read(fd, 64)
                    if b"\x03" in ch:
                        raise KeyboardInterrupt
                    if b" " in ch:
                        last_space_time = time.monotonic()

                if time.monotonic() - last_space_time >= PTT_RELEASE_SEC or recorded_sec >= MAX_PHRASE_SEC:
                    break
    finally:
        termios.tcflush(fd, termios.TCIFLUSH)
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)

    if not chunks:
        return None
    return np.concatenate(chunks)


def confident_text(segments: list[dict]) -> str:
    """자신 없는 구간(잡음을 말로 지어낸 것)은 버리고 이어붙임."""
    return "".join(seg["text"] for seg in segments if seg["avg_logprob"] >= MIN_LOGPROB)


def transcribe(wav: bytes) -> str:
    from groq import Groq

    result = Groq(api_key=GROQ_API_KEY).audio.transcriptions.create(
        file=("speech.wav", wav),
        model=MODEL,
        language="ko",
        prompt=PROMPT,
        temperature=0.0,
        response_format="verbose_json",
    )
    segments = getattr(result, "segments", None) or result.model_extra.get("segments", [])
    text = clean_text(confident_text(segments))
    if not text and segments:  # 버린 이유 보기 (MIN_LOGPROB 조절용)
        dropped = ", ".join(f"{seg['text'].strip()!r}({seg['avg_logprob']:.2f})" for seg in segments)
        print(f"(무시한 소리: {dropped})")
    return text


def listen(ptt: bool = True) -> str:
    """한 문장 들을 때까지 대기 후 텍스트 반환. 못 알아들으면 빈 문자열."""
    if not GROQ_API_KEY:
        return input("나: ").strip()  # 키 없으면 키보드로 개발

    try:
        samples = record_ptt() if ptt else record()
        if samples is None:
            return ""
        print("음성 분석 중...")
        t0 = time.monotonic()
        text = transcribe(to_wav(samples))
        print(f"(음성 인식 {time.monotonic() - t0:.1f}초)")
    except KeyboardInterrupt:
        raise
    except Exception as error:  # 마이크·네트워크 오류로 대화 안 끝나게
        print(f"⚠️ 음성 인식 오류: {error!r}")
        return ""
    if text:
        print(f"나: {text}")
    return text
