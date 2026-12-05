"""vision/classifier.py 재료 분류 CNN 힌트 테스트. 실제 모델 대신 가짜 예측으로 확인."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from core.prompt import build_system_prompt
from vision import classifier
from vision.train_cnn import IMG_SIZE, load_image


def _fake(top: list[tuple[str, float]]):
    return lambda jpeg: top


def test_hint_lists_confident_predictions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([("간장", 0.93), ("두부", 0.04), ("우유", 0.03)]))
    monkeypatch.setattr(classifier, "_labels", [])
    assert classifier.hint(b"jpg") == "간장 93%"


def test_hint_tells_known_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([("대파", 0.98)]))
    monkeypatch.setattr(classifier, "_labels", ["간장", "대파", classifier.BACKGROUND])
    assert classifier.hint(b"jpg") == "대파 98% (이 모델은 간장, 대파만 구분함)"


def test_hint_none_when_unsure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([("간장", 0.45), ("두부", 0.40)]))
    assert classifier.hint(b"jpg") is None


def test_hint_background_class(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([(classifier.BACKGROUND, 0.88), ("간장", 0.10)]))
    assert classifier.hint(b"jpg").startswith("재료가 안 보임")


def test_hint_none_without_model(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(classifier, "MODEL_PATH", tmp_path / "none.keras")
    monkeypatch.setattr(classifier, "_model", None)
    assert classifier.predict(b"jpg") == []
    assert classifier.hint(b"jpg") is None


def test_prompt_shows_hint_only_when_given() -> None:
    base = {"today": "2026-12-04", "ingredients": [], "cooking": None, "preferences": {}}
    assert "사진 분류 모델(CNN) 판단: 간장 93%" in build_system_prompt({**base, "vision_hint": "간장 93%"})
    assert "판단: " not in build_system_prompt(base).split("# 지금 상태")[1].split("사진 규칙")[0]


def test_load_image_same_shape_for_bytes_and_path(tmp_path) -> None:
    img = np.zeros((480, 640, 3), np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    path = tmp_path / "한글.jpg"
    buf.tofile(str(path))
    assert load_image(buf.tobytes()).shape == load_image(path).shape == (IMG_SIZE, IMG_SIZE, 3)
