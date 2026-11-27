
import asyncio
import os
import time

import edge_tts
from reachy_mini import ReachyMini


async def create_voice():
    text = "안녕하세요! 저는 리치미니입니다. 만나서 반갑습니다. 오늘도 좋은 하루 보내세요!"
    voice = "ko-KR-SunHiNeural"

    communicate = edge_tts.Communicate(text, voice)
    await communicate.save("reachy_voice.mp3")


def main():
    asyncio.run(create_voice())

    file_path = os.path.abspath("reachy_voice.mp3")

    print("Reachy Mini 연결 중...")

    with ReachyMini(
        use_sim=True,
        media_backend="webrtc",
        log_level="INFO"
    ) as mini:

        print("연결 성공!")

        if mini.media.audio is None:
            raise RuntimeError("오디오 초기화 실패")

        try:
            # 음성 반응형 머리 움직임 활성화
            mini.enable_wobbling()
            print("머리 움직임 활성화!")

            # 음성 재생
            mini.media.play_sound(file_path)
            print("리치미니가 말하는 중...")

            time.sleep(10)

        finally:
            # 머리 움직임 종료
            mini.disable_wobbling()
            print("대화 종료!")

if __name__ == "__main__":
    main()
