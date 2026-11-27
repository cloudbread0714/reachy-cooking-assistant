
import asyncio
import ollama
import edge_tts
import pygame
import speech_recognition as sr
import os

# =====================================
# CHEF REACHY - VOICE AI
# =====================================

SYSTEM_PROMPT = """
너는 Reachy Mini라는 이름의 AI 요리사 로봇이야.

성격:
- 친절하고 유머러스해.
- 요리 지식이 풍부해.
- 사람과 자연스럽게 대화해.
- 한국어로 답변해.

답변 규칙:
- 자연스럽고 간결하게 대답해.
- 요리 질문에는 구체적인 조리법을 알려줘.
- 대화하듯 편안하게 말해.
"""

VOICE = "ko-KR-SunHiNeural"
AUDIO_FILE = "chef_reachy_output.mp3"

recognizer = sr.Recognizer()

recognizer.pause_threshold = 0.8
recognizer.non_speaking_duration = 0.5
recognizer.dynamic_energy_threshold = True

pygame.mixer.init()


# =====================================
# 1. 음성 인식 (STT)
# =====================================

def listen():

    try:
        with sr.Microphone() as source:

            print("\n주변 소음을 측정합니다...")
            recognizer.adjust_for_ambient_noise(
                source,
                duration=0.5
            )

            print("🎤 Reachy가 듣고 있습니다!")

            audio = recognizer.listen(
                source,
                timeout=10,
                phrase_time_limit=8
            )

        print("음성을 분석하고 있습니다...")

        text = recognizer.recognize_google(
            audio,
            language="ko-KR"
        )

        print("사용자:", text)

        return text

    except sr.WaitTimeoutError:
        print("음성이 입력되지 않았습니다.")
        return None

    except sr.UnknownValueError:
        print("음성을 이해하지 못했습니다.")
        return None

    except sr.RequestError as e:
        print("음성 인식 서버 오류:", e)
        return None

    except Exception as e:
        print("마이크 오류:", e)
        return None


# =====================================
# 2. AI 답변 생성 (Gemma3)
# =====================================

def ask_chef(user_input):

    response = ollama.chat(
        model="gemma3:4b",
        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT
            },
            {
                "role": "user",
                "content": user_input
            }
        ]
    )

    return response["message"]["content"]


# =====================================
# 3. 음성 출력 (TTS)
# =====================================

async def speak(text):

    communicate = edge_tts.Communicate(
        text,
        VOICE
    )

    await communicate.save(AUDIO_FILE)

    pygame.mixer.music.load(AUDIO_FILE)
    pygame.mixer.music.play()

    while pygame.mixer.music.get_busy():
        await asyncio.sleep(0.1)

    pygame.mixer.music.unload()

    if os.path.exists(AUDIO_FILE):
        os.remove(AUDIO_FILE)


# =====================================
# 4. 메인 프로그램
# =====================================

async def main():

    print("================================")
    print("       CHEF REACHY VOICE AI")
    print("================================")
    print("음성 대화를 시작합니다.")
    print("종료하려면 키보드로 quit 입력\n")

    while True:

        user_input = listen()

        if user_input is None:
            continue

        if user_input.lower() == "quit":
            print("Reachy: 다음에 또 만나요!")
            break

        try:

            print("\nReachy가 생각하고 있습니다...")

            answer = ask_chef(user_input)

            print("\nReachy:", answer)

            await speak(answer)

        except Exception as e:
            print("오류 발생:", e)


# =====================================
# 5. 프로그램 실행
# =====================================

if __name__ == "__main__":

    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\n프로그램을 종료합니다.")

    finally:
        pygame.mixer.quit()
