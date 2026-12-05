"""학습한 재료 분류 CNN 으로 사진 예측 → LLM 에 참고로 넘길 한 줄. (담당: 강유진)

모델: vision/train_cnn.py 가 만든 data/models/ingredient_cnn.keras (MobileNetV3Small 전이학습)
- 최종 판단은 Gemini 가 사진을 직접 보고 함. CNN 결과는 "참고"로만 프롬프트에 들어감
  (CNN 은 학습한 재료만 알아서, 처음 보는 재료를 엉뚱한 이름으로 확신할 수 있음)
- 모델 파일이나 TensorFlow 가 없으면 조용히 꺼짐 → 예전처럼 Gemini 만 씀
- VISION_CNN=0 이면 안 씀
"""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any

from vision.train_cnn import LABELS_PATH, MODEL_PATH, load_image

BACKGROUND = "없음"   # 재료 없이 찍은 배경 클래스 이름 (vision/collect.py 로 모을 때 같은 이름)
MIN_CONFIDENCE = 0.6  # 이보다 낮으면 "모르겠음" 으로 보고 힌트 안 줌
TOP_K = 3

log = logging.getLogger(__name__)
_lock = threading.Lock()
_model: Any = None
_labels: list[str] = []
_failed = False


def enabled() -> bool:
    return os.getenv("VISION_CNN", "1") != "0" and not _failed and MODEL_PATH.exists() and LABELS_PATH.exists()


def _load() -> bool:
    global _model, _labels, _failed
    if _model is not None:
        return True
    if not enabled():
        return False
    try:
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")  # TensorFlow 시작 로그 숨김
        import keras

        # 둘 다 읽고 맞는지 확인한 뒤에만 전역에 넣음 (라벨만 실패해서 반쪽 상태로 남지 않게)
        model = keras.models.load_model(MODEL_PATH)
        labels = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
        if not isinstance(labels, list) or len(labels) != model.output_shape[-1]:
            raise ValueError(f"라벨 {len(labels) if isinstance(labels, list) else '?'}개가 모델 출력 수와 다름")
        _model, _labels = model, [str(name) for name in labels]
        return True
    except Exception as e:  # TensorFlow 없음, 모델 파일 깨짐 등. 시연 중에 죽으면 안 됨
        _failed = True
        log.warning("재료 분류 CNN 끔: %s", e)
        return False


def predict(jpeg: bytes) -> list[tuple[str, float]]:
    """사진 → [(재료, 확률)] 확률 높은 순 TOP_K 개. 못 쓰면 []."""
    with _lock:
        if not _load():
            return []
        try:
            probs = _model.predict(load_image(jpeg)[None], verbose=0)[0]
        except Exception as e:
            log.warning("재료 분류 실패: %s", e)
            return []
    order = probs.argsort()[::-1][:TOP_K]
    return [(_labels[i], float(probs[i])) for i in order]


def hint(jpeg: bytes) -> str | None:
    """LLM 프롬프트에 넣을 한 줄. 확신이 낮으면 None (헷갈리게 하지 않게)."""
    top = predict(jpeg)
    if not top or top[0][1] < MIN_CONFIDENCE:
        return None
    label, prob = top[0]
    if label == BACKGROUND:
        return f"재료가 안 보임 ({BACKGROUND} {prob:.0%})"
    guess = ", ".join(f"{name} {p:.0%}" for name, p in top if name != BACKGROUND and p >= 0.05)
    # 처음 보는 재료(오이 등)도 아는 재료 중 하나로 확신해서, 아는 재료 목록을 같이 넘김
    known = [name for name in _labels if name != BACKGROUND]
    return f"{guess} (이 모델은 {', '.join(known)}만 구분함)" if known else guess


def warm_up() -> None:
    """프로그램 시작할 때 백그라운드로 모델 미리 로딩 (TensorFlow import 가 몇 초 걸려서)."""
    def _run() -> None:
        with _lock:
            _load()

    if enabled():
        threading.Thread(target=_run, daemon=True).start()
