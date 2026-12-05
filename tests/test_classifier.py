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


def test_hint_counts_labels_when_many(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([("대파", 0.98)]))
    monkeypatch.setattr(classifier, "_labels", [f"재료{i}" for i in range(60)] + [classifier.BACKGROUND])
    assert classifier.hint(b"jpg") == "대파 98% (이 모델은 주방 재료 60가지만 구분함)"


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


class _FakeModel:
    output_shape = (None, 3)


def _fake_keras(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    keras = types.SimpleNamespace(models=types.SimpleNamespace(load_model=lambda path: _FakeModel()))
    monkeypatch.setitem(sys.modules, "keras", keras)


def _model_files(monkeypatch: pytest.MonkeyPatch, tmp_path, labels_text: str) -> None:
    (tmp_path / "m.keras").write_bytes(b"x")
    (tmp_path / "labels.json").write_text(labels_text, encoding="utf-8")
    monkeypatch.setattr(classifier, "MODEL_PATH", tmp_path / "m.keras")
    monkeypatch.setattr(classifier, "LABELS_PATH", tmp_path / "labels.json")
    monkeypatch.setattr(classifier, "_model", None)
    monkeypatch.setattr(classifier, "_labels", [])
    monkeypatch.setattr(classifier, "_failed", False)
    _fake_keras(monkeypatch)


def test_broken_labels_leave_no_half_loaded_model(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # 모델은 읽혔는데 라벨이 깨지면 모델도 안 남아야 다음 호출이 성공으로 착각 안 함
    _model_files(monkeypatch, tmp_path, "{깨진 json")
    assert classifier._load() is False
    assert classifier._model is None and classifier._labels == []
    assert classifier._load() is False  # 계속 꺼진 상태


def test_label_count_must_match_model(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    _model_files(monkeypatch, tmp_path, '["간장", "대파"]')  # 모델 출력은 3개
    assert classifier._load() is False
    assert classifier._model is None


def test_load_sets_model_and_labels_together(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    _model_files(monkeypatch, tmp_path, '["간장", "대파", "없음"]')
    assert classifier._load() is True
    assert classifier._labels == ["간장", "대파", "없음"]


def test_most_confused_pairs() -> None:
    from vision.train_cnn import most_confused

    labels = ["토마토", "방울토마토", "사과"]
    pairs = most_confused([0, 0, 0, 1, 2], [1, 1, 0, 0, 2], labels)
    assert pairs == [{"true": "토마토", "pred": "방울토마토", "count": 2},
                     {"true": "방울토마토", "pred": "토마토", "count": 1}]


def test_hint_defers_confusable_to_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classifier, "predict", _fake([("감자", 0.81), ("고구마", 0.15)]))
    monkeypatch.setattr(classifier, "_labels", ["감자", "고구마", classifier.BACKGROUND])
    assert classifier.hint(b"jpg") == "감자, 고구마 중 하나 (CNN 이 잘 구분 못 하는 재료라 사진을 보고 직접 판단)"
