"""8종 감정 모션 순차 테스트 스크립트."""

from __future__ import annotations

import argparse
import time

from core.schema import EMOTIONS
from motion.emotions import EmotionPlayer


def main() -> None:
    parser = argparse.ArgumentParser(description="Reachy Mini 감정 모션 데모")
    parser.add_argument(
        "--no-robot",
        action="store_true",
        help="로봇/시뮬레이터 연결 없이 콘솔 출력만 확인",
    )
    args = parser.parse_args()

    if args.no_robot:
        player = EmotionPlayer(mini=None)
        for emotion in EMOTIONS:
            player.play(emotion)
            player.wait()
            time.sleep(0.3)
        return

    from reachy_mini import ReachyMini

    with ReachyMini(media_backend="no_media") as mini:
        player = EmotionPlayer(mini=mini)
        for emotion in EMOTIONS:
            print(f"Playing: {emotion}")
            player.play(emotion)
            player.wait()
            time.sleep(0.5)


if __name__ == "__main__":
    main()
