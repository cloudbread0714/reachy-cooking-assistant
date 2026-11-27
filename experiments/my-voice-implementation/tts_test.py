import asyncio
import edge_tts
import pygame
import os

async def main():
    print("1. 음성 생성 시작")

    text = "안녕하세요! 저는 리치미니입니다. 만나서 반갑습니다."
    voice = "ko-KR-SunHiNeural"

    communicate = edge_tts.Communicate(text, voice)
    await communicate.save("reachy_voice.mp3")

    print("2. 음성 파일 생성 완료")

    print("3. 스피커 재생 시작")
    pygame.mixer.init()
    pygame.mixer.music.load("reachy_voice.mp3")
    pygame.mixer.music.play()

    while pygame.mixer.music.get_busy():
        await asyncio.sleep(0.1)

    pygame.mixer.quit()
    print("4. 재생 완료")

if __name__ == "__main__":
    asyncio.run(main())

