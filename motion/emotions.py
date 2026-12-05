"""Reachy Mini 감정 표현 모션 재생 모듈."""

from __future__ import annotations

import logging
import math
import threading
from typing import Any

from core.schema import EMOTIONS

log = logging.getLogger(__name__)

try:
    from reachy_mini.utils import create_head_pose
except ImportError:  # --no-robot 또는 경량 테스트 환경 대응
    create_head_pose = None  # type: ignore[assignment]


# (x_mm, y_mm, z_mm, roll_deg, pitch_deg, yaw_deg, right_ant_deg, left_ant_deg, duration_sec)
Keyframe = tuple[float, float, float, float, float, float, float, float, float]

NEUTRAL_KEYFRAME: Keyframe = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.50)

EMOTION_SEQUENCES: dict[str, list[Keyframe]] = {
    "happy": [
        (4.0, 8.0, 10.0, 16.0, -14.0, 8.0, 45.0, 30.0, 0.40),
        (4.0, -8.0, 11.0, -16.0, -14.0, -8.0, 30.0, 45.0, 0.40),
        (3.0, 6.0, 9.0, 12.0, -12.0, 6.0, 45.0, 45.0, 0.38),
        (2.0, -4.0, 8.0, -8.0, -10.0, -4.0, 35.0, 35.0, 0.38),
    ],
    "sad": [
        (-6.0, 0.0, -11.0, 6.0, 20.0, -6.0, -55.0, -55.0, 0.70),
        (-8.0, 0.0, -14.0, -8.0, 25.0, 8.0, -65.0, -65.0, 0.75),
        (-8.0, 0.0, -14.0, 4.0, 24.0, -4.0, -60.0, -60.0, 0.55),
    ],
    "curious": [
        (10.0, 4.0, 5.0, 22.0, -10.0, 16.0, 50.0, -30.0, 0.52),
        (12.0, 6.0, 6.0, 24.0, -12.0, 22.0, 55.0, -35.0, 0.58),
        (12.0, 6.0, 6.0, 22.0, -12.0, 20.0, 50.0, -30.0, 0.50),
    ],
    "confused": [
        (-6.0, 6.0, 2.0, 20.0, 4.0, -14.0, 45.0, -45.0, 0.46),
        (-6.0, -6.0, 2.0, -20.0, 4.0, 14.0, -45.0, 45.0, 0.48),
        (-5.0, 5.0, 1.0, 16.0, 2.0, -10.0, 40.0, -40.0, 0.42),
        (-5.0, 5.0, 1.0, 16.0, 2.0, -10.0, 35.0, -35.0, 0.40),
    ],
    "nod": [
        (4.0, 0.0, -6.0, 0.0, 22.0, 0.0, 35.0, 35.0, 0.40),
        (0.0, 0.0, 6.0, 0.0, -12.0, 0.0, 15.0, 15.0, 0.38),
        (4.0, 0.0, -5.0, 0.0, 20.0, 0.0, 35.0, 35.0, 0.40),
    ],
    "shake": [
        (-4.0, 4.0, 0.0, -6.0, 8.0, 32.0, -45.0, -45.0, 0.35),
        (-4.0, -4.0, 0.0, 6.0, 8.0, -32.0, -45.0, -45.0, 0.36),
        (-4.0, 3.0, 0.0, -5.0, 8.0, 28.0, -45.0, -45.0, 0.35),
        (-4.0, -3.0, 0.0, 5.0, 8.0, -28.0, -45.0, -45.0, 0.35),
        (-2.0, 0.0, 0.0, 0.0, 5.0, 14.0, -35.0, -35.0, 0.28),
    ],
    "think": [
        (-6.0, -4.0, 8.0, 14.0, -20.0, 24.0, 50.0, -20.0, 0.56),
        (-6.0, -4.0, 9.0, 16.0, -22.0, 26.0, 55.0, 25.0, 0.45),
        (-6.0, -4.0, 8.0, 14.0, -20.0, 24.0, 50.0, -20.0, 0.45),
        (-6.0, -4.0, 8.0, 14.0, -20.0, 24.0, 50.0, -20.0, 0.50),
    ],
    "excited": [
        (6.0, 8.0, 11.0, 15.0, -15.0, 10.0, 50.0, 20.0, 0.34),
        (6.0, -8.0, 12.0, -15.0, -16.0, -10.0, -40.0, 50.0, 0.36),
        (8.0, 8.0, 13.0, 16.0, -18.0, 12.0, 50.0, -40.0, 0.36),
        (6.0, -8.0, 12.0, -16.0, -16.0, -12.0, -35.0, 50.0, 0.36),
        (5.0, 4.0, 11.0, 10.0, -14.0, 6.0, 45.0, 45.0, 0.34),
    ],
}


def normalize_emotion(emotion: str | None) -> str:
    """유효한 감정 이름이면 정규화해 반환하고, 미정의 값이면 'nod'로 폴백한다."""
    if isinstance(emotion, str):
        cleaned = emotion.strip().lower()
        if cleaned in EMOTIONS:
            return cleaned
    return "nod"


class EmotionPlayer:
    """Reachy Mini의 감정 모션을 백그라운드 스레드에서 비동기로 재생한다."""

    def __init__(self, mini: Any = None) -> None:
        self.mini = mini
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None

    def play(self, emotion: str) -> None:
        """감정 모션을 백그라운드 스레드에서 시작하고 즉시 리턴한다."""
        target_emotion = normalize_emotion(emotion)

        with self._lock:
            if self._stop_event is not None:
                self._stop_event.set()
            prev_thread = self._thread

        if prev_thread is not None and prev_thread.is_alive():
            prev_thread.join(timeout=1.0)

        if self.mini is None:
            print(f"[{target_emotion}]")
            return

        stop_event = threading.Event()
        worker = threading.Thread(
            target=self._run_sequence,
            args=(target_emotion, stop_event),
            name=f"emotion-{target_emotion}",
            daemon=True,
        )

        with self._lock:
            self._stop_event = stop_event
            self._thread = worker

        worker.start()

    def wait(self) -> None:
        """현재 재생 중인 모션 스레드가 끝날 때까지 대기한다."""
        with self._lock:
            worker = self._thread

        if worker is not None and worker.is_alive():
            worker.join()

    def _run_sequence(self, emotion: str, stop_event: threading.Event) -> None:
        """키프레임 시퀀스를 순차 실행한 뒤 중립 자세로 복귀한다."""
        sequence = EMOTION_SEQUENCES.get(emotion, EMOTION_SEQUENCES["nod"])

        for frame in sequence:
            if stop_event.is_set():
                return
            self._move_to_keyframe(frame)

        if not stop_event.is_set():
            self._move_to_keyframe(NEUTRAL_KEYFRAME)

    def _move_to_keyframe(self, frame: Keyframe) -> None:
        """시뮬레이터가 막 켜져서 바쁘면 goto_target 이 시간 초과남. 스레드가 죽지 않게 그 동작만 건너뜀."""
        try:
            self._goto_keyframe(frame)
        except TimeoutError:
            log.warning("모션 시간 초과, 이 동작은 건너뜀")

    def _goto_keyframe(self, frame: Keyframe) -> None:
        """단일 키프레임을 Reachy Mini 타깃 명령으로 변환해 실행한다."""
        if self.mini is None:
            return

        x, y, z, roll, pitch, yaw, right_ant_deg, left_ant_deg, duration = frame
        antennas_rad = [math.radians(right_ant_deg), math.radians(left_ant_deg)]

        if create_head_pose is not None:
            head_pose = create_head_pose(
                x=x,
                y=y,
                z=z,
                roll=roll,
                pitch=pitch,
                yaw=yaw,
                mm=True,
                degrees=True,
            )
        else:
            head_pose = {
                "x": x,
                "y": y,
                "z": z,
                "roll": roll,
                "pitch": pitch,
                "yaw": yaw,
            }

        self.mini.goto_target(
            head=head_pose,
            antennas=antennas_rad,
            duration=duration,
        )
