
import speech_recognition as sr

recognizer = sr.Recognizer()

# 녹음 설정
recognizer.pause_threshold = 0.8
recognizer.non_speaking_duration = 0.5
recognizer.dynamic_energy_threshold = True

print("마이크 테스트를 시작합니다.")

try:
    with sr.Microphone() as source:
        print("주변 소음을 측정합니다...")
        recognizer.adjust_for_ambient_noise(source, duration=1)

        print("지금 말씀하세요!")

        audio = recognizer.listen(
            source,
            timeout=10,
            phrase_time_limit=8
        )

    print("음성 분석 중...")

    text = recognizer.recognize_google(
        audio,
        language="ko-KR"
    )

    print("인식된 음성:", text)

except sr.WaitTimeoutError:
    print("음성이 입력되지 않았습니다.")

except sr.UnknownValueError:
    print("음성을 인식하지 못했습니다.")

except sr.RequestError as e:
    print("음성 인식 오류:", e)

except Exception as e:
    print("오류 발생:", e)
