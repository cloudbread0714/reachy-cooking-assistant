"""CNN 학습용 재료 사진 모으기 (웹캠 연속 촬영). (담당: 강유진)

uv run python -m vision.collect 간장            # 간장 사진 찍기
uv run python -m vision.collect 없음            # 재료 없이 빈 화면·손만 (배경 클래스)

창이 뜨면
  스페이스바 : 찍기 시작/멈춤 (0.15초마다 한 장)
  q / ESC    : 끝
재료를 들고 천천히 돌리고, 가까이·멀리, 위치도 바꿔 가며 찍기. 재료당 80~150장 권장
저장: data/vision_dataset/<재료명>/<시각>.jpg  (커밋 안 함)
"""

from __future__ import annotations

import argparse
import time

import cv2

from core.config import DATA_DIR
from vision.camera import CAMERA_INDEX, MIN_SHARPNESS, preprocess, sharpness

DATASET_DIR = DATA_DIR / "vision_dataset"
INTERVAL_SEC = 0.15
MAX_READ_FAILS = 60  # 연속 읽기 실패 약 3초(50ms x 60)면 카메라 끊긴 걸로 봄


def main() -> None:
    parser = argparse.ArgumentParser(description="CNN 학습용 재료 사진 모으기")
    parser.add_argument("label", help="재료 이름 (폴더 이름이 됨). 배경은 '없음'")
    parser.add_argument("--camera", type=int, default=CAMERA_INDEX)
    args = parser.parse_args()

    out = DATASET_DIR / args.label.strip()
    out.mkdir(parents=True, exist_ok=True)
    count = len(list(out.glob("*.jpg")))

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise SystemExit(f"카메라 {args.camera} 를 못 엶 (.env 의 CAMERA_INDEX 확인)")

    recording = False
    last = 0.0
    skipped = 0
    fails = 0
    window = "collect (space: start/stop, q: quit)"
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                # 카메라 끊겨도 q/ESC 받고, 계속 실패하면 끝냄 (바쁜 루프 방지로 잠깐 쉼)
                fails += 1
                if fails >= MAX_READ_FAILS:
                    print("카메라에서 사진을 계속 못 읽어서 종료함")
                    break
                if (cv2.waitKey(50) & 0xFF) in (ord("q"), 27):
                    break
                continue
            fails = 0
            now = time.time()
            if recording and now - last >= INTERVAL_SEC:
                last = now
                if sharpness(frame) < MIN_SHARPNESS:  # 흔들린 사진은 버림
                    skipped += 1
                else:
                    cv2.imwrite(str(out / f"{int(now * 1000)}.jpg"), preprocess(frame))
                    count += 1

            view = frame.copy()
            color = (0, 0, 255) if recording else (200, 200, 200)
            cv2.circle(view, (30, 30), 12, color, -1)
            cv2.putText(view, f"{count} saved", (55, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, color, 2)
            cv2.imshow(window, view)

            key = cv2.waitKey(1) & 0xFF
            if key == ord(" "):
                recording = not recording
            elif key in (ord("q"), 27):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
    print(f"{args.label}: 총 {count}장 ({out}), 흐려서 버린 사진 {skipped}장")


if __name__ == "__main__":
    main()
