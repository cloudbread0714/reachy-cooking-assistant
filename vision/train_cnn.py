"""재료 사진 분류 CNN 학습 (Keras). (담당: 강유진)

uv run --group dl python -m vision.train_cnn                    # 전이학습 모델 (기본, 앱에서 씀)
uv run --group dl python -m vision.train_cnn --arch scratch     # 처음부터 학습하는 CNN (비교용)
uv run --group dl python -m vision.train_cnn --kfold 5          # 전이학습 모델 5-fold 교차검증

데이터: data/vision_dataset/<재료명>/*.jpg  (vision/collect.py 로 모음)
- train/test = 8:2, random_state=123, 클래스 비율 유지 (stratify)
- 데이터 증강: 좌우 뒤집기·회전·확대·밝기·대비 (학습 때만 적용되는 Keras 전처리 층)
- transfer: ImageNet 으로 학습된 MobileNetV3Small 의 특징 추출 부분은 고정하고 분류 층만 새로 학습
- scratch : Conv2D-MaxPooling 3단 + Dropout 으로 처음부터 학습
- EarlyStopping: train 에서 떼어낸 검증 셋(15%)의 val_loss 가 안 줄면 멈추고 가장 좋았던 가중치로 되돌림

결과: data/models/
  ingredient_cnn.keras, ingredient_cnn_labels.json   (transfer 일 때만. 앱이 불러 씀)
  <arch>_curve.png      학습곡선 (loss, accuracy)
  <arch>_confusion.png  혼동행렬
  <arch>_report.json    train/test 정확도, 클래스별 precision/recall/f1
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from core.config import DATA_DIR

DATASET_DIR = DATA_DIR / "vision_dataset"
MODEL_DIR = DATA_DIR / "models"
MODEL_PATH = MODEL_DIR / "ingredient_cnn.keras"
LABELS_PATH = MODEL_DIR / "ingredient_cnn_labels.json"
IMG_SIZE = 224
TEST_SIZE = 0.2
VAL_SIZE = 0.15  # train 중 EarlyStopping 검증용 비율 (test 셋과 별개)
RANDOM_STATE = 123


# ---------------------------------------------------------------- 데이터

def load_image(source: str | Path | bytes) -> np.ndarray:
    """파일 경로나 JPEG 바이트 → (IMG_SIZE, IMG_SIZE, 3) RGB float32 (0~255). 학습·예측 공통."""
    import cv2

    if isinstance(source, bytes):
        bgr = cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR)
    else:
        bgr = cv2.imdecode(np.fromfile(str(source), np.uint8), cv2.IMREAD_COLOR)  # 한글 경로 대응
    if bgr is None:
        raise ValueError(f"이미지를 못 읽음: {source if not isinstance(source, bytes) else 'bytes'}")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return cv2.resize(rgb, (IMG_SIZE, IMG_SIZE), interpolation=cv2.INTER_AREA).astype("float32")


def load_dataset(root: Path | None = None) -> tuple[np.ndarray, np.ndarray, list[str]]:
    root = root or DATASET_DIR
    labels = sorted(p.name for p in root.iterdir() if p.is_dir() and any(p.glob("*.jpg")))
    if len(labels) < 2:
        raise SystemExit(f"클래스가 2개 이상 필요함: {root} (vision/collect.py 로 먼저 모으기)")
    xs, ys = [], []
    for i, label in enumerate(labels):
        for path in sorted((root / label).glob("*.jpg")):
            xs.append(load_image(path))
            ys.append(i)
    return np.stack(xs), np.array(ys), labels


# ---------------------------------------------------------------- 모델

def augmentation():
    """데이터 증강 층. model.fit 때만 동작하고 predict 땐 그대로 통과."""
    from keras import Sequential, layers

    return Sequential(
        [
            layers.RandomFlip("horizontal"),
            layers.RandomRotation(0.08),
            layers.RandomZoom(0.15),
            layers.RandomBrightness(0.15, value_range=(0, 255)),
            layers.RandomContrast(0.15),
        ],
        name="augmentation",
    )


def build_transfer(n_classes: int):
    """MobileNetV3Small 전이학습. 입력 0~255 그대로 (모델 안에 정규화 포함)."""
    import keras
    from keras import layers

    base = keras.applications.MobileNetV3Small(
        weights="imagenet", include_top=False, input_shape=(IMG_SIZE, IMG_SIZE, 3), include_preprocessing=True
    )
    base.trainable = False  # ImageNet 가중치 고정, 새로 붙인 층만 학습
    inputs = keras.Input((IMG_SIZE, IMG_SIZE, 3))
    x = augmentation()(inputs)
    x = base(x, training=False)
    x = layers.GlobalAveragePooling2D()(x)
    x = layers.Dropout(0.3)(x)
    x = layers.Dense(128, activation="relu")(x)
    x = layers.Dropout(0.3)(x)
    outputs = layers.Dense(n_classes, activation="softmax")(x)
    model = keras.Model(inputs, outputs, name="mobilenetv3_transfer")
    model.compile(optimizer=keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    return model


def build_scratch(n_classes: int):
    """처음부터 학습하는 작은 CNN (전이학습과 비교용)."""
    import keras
    from keras import layers

    inputs = keras.Input((IMG_SIZE, IMG_SIZE, 3))
    x = augmentation()(inputs)
    x = layers.Rescaling(1.0 / 255)(x)
    for filters in (32, 64, 128):
        x = layers.Conv2D(filters, 3, padding="same", activation="relu")(x)
        x = layers.MaxPooling2D()(x)
        x = layers.Dropout(0.2)(x)
    x = layers.GlobalAveragePooling2D()(x)
    x = layers.Dense(128, activation="relu")(x)
    x = layers.Dropout(0.4)(x)
    outputs = layers.Dense(n_classes, activation="softmax")(x)
    model = keras.Model(inputs, outputs, name="scratch_cnn")
    model.compile(optimizer=keras.optimizers.Adam(1e-3), loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    return model


BUILDERS = {"transfer": build_transfer, "scratch": build_scratch}


def fit(model, x_tr, y_tr, epochs: int, batch: int):
    """train 에서 VAL_SIZE 만큼 검증용으로 떼서 EarlyStopping. test 셋은 학습 중에 절대 안 봄."""
    import keras
    from sklearn.model_selection import train_test_split

    x_tr, x_val, y_tr, y_val = train_test_split(
        x_tr, y_tr, test_size=VAL_SIZE, random_state=RANDOM_STATE, stratify=y_tr
    )
    stop = keras.callbacks.EarlyStopping(monitor="val_loss", patience=5, restore_best_weights=True)
    return model.fit(
        x_tr, y_tr, validation_data=(x_val, y_val), epochs=epochs, batch_size=batch, callbacks=[stop], verbose=2
    )


# ---------------------------------------------------------------- 결과 저장

def save_curve(history, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    h = history.history
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4))
    a1.plot(h["loss"], label="train")
    a1.plot(h["val_loss"], label="val")
    a1.set_title("loss")
    a2.plot(h["accuracy"], label="train")
    a2.plot(h["val_accuracy"], label="val")
    a2.set_title("accuracy")
    for a in (a1, a2):
        a.set_xlabel("epoch")
        a.legend()
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def save_confusion(y_true, y_pred, labels: list[str], path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from sklearn.metrics import ConfusionMatrixDisplay

    # 한글 라벨 깨짐 방지 (맥: AppleGothic, 윈도우: Malgun Gothic)
    for name in ("AppleGothic", "Malgun Gothic", "NanumGothic"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False

    many = len(labels) > 15  # 클래스가 많으면 칸 숫자는 빼고 색만 (숫자가 겹쳐서 안 보임)
    side = min(1.0 * len(labels) + 3, 16)
    fig, ax = plt.subplots(figsize=(side, side - 1))
    ConfusionMatrixDisplay.from_predictions(
        y_true, y_pred, labels=list(range(len(labels))), display_labels=labels, ax=ax,
        colorbar=many, include_values=not many, xticks_rotation=90 if many else "horizontal",
    )
    if many:
        ax.tick_params(labelsize=7)
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def most_confused(y_true, y_pred, labels: list[str], n: int = 10) -> list[dict]:
    """가장 많이 헷갈린 (정답, 예측) 쌍. 클래스가 많으면 혼동행렬 그림보다 이게 읽기 쉬움."""
    from collections import Counter

    pairs = Counter((int(t), int(p)) for t, p in zip(y_true, y_pred) if t != p)
    return [{"true": labels[t], "pred": labels[p], "count": c} for (t, p), c in pairs.most_common(n)]


# ---------------------------------------------------------------- 실행

def train_once(arch: str, epochs: int, batch: int) -> None:
    import keras
    from sklearn.metrics import accuracy_score, classification_report
    from sklearn.model_selection import train_test_split

    keras.utils.set_random_seed(RANDOM_STATE)
    x, y, labels = load_dataset()
    x_tr, x_te, y_tr, y_te = train_test_split(x, y, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y)
    print(f"클래스 {len(labels)}개 {labels} / train {len(x_tr)}장, test {len(x_te)}장")

    model = BUILDERS[arch](len(labels))
    history = fit(model, x_tr, y_tr, epochs, batch)

    pred_tr = model.predict(x_tr, verbose=0).argmax(1)
    pred_te = model.predict(x_te, verbose=0).argmax(1)
    report = {
        "arch": arch,
        "labels": labels,
        "n_train": int(len(x_tr)),
        "n_test": int(len(x_te)),
        "epochs_run": len(history.history["loss"]),
        "train_accuracy": round(float(accuracy_score(y_tr, pred_tr)), 4),
        "test_accuracy": round(float(accuracy_score(y_te, pred_te)), 4),
        "most_confused": most_confused(y_te, pred_te, labels),
        "per_class": classification_report(
            y_te, pred_te, labels=list(range(len(labels))), target_names=labels, output_dict=True, zero_division=0
        ),
    }

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    save_curve(history, MODEL_DIR / f"{arch}_curve.png", f"{arch} learning curve")
    save_confusion(y_te, pred_te, labels, MODEL_DIR / f"{arch}_confusion.png", f"{arch} confusion matrix (test)")
    (MODEL_DIR / f"{arch}_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if arch == "transfer":
        model.save(MODEL_PATH)
        LABELS_PATH.write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")
        print(f"모델 저장: {MODEL_PATH}")
    print(f"train accuracy {report['train_accuracy']:.3f} / test accuracy {report['test_accuracy']:.3f}")


def kfold(k: int, epochs: int, batch: int) -> None:
    """전이학습 모델 K-fold 교차검증 (Stratified). 데이터가 적을 때 정확도가 우연인지 확인용."""
    import keras
    from sklearn.model_selection import StratifiedKFold

    x, y, labels = load_dataset()
    scores = []
    for i, (tr, te) in enumerate(StratifiedKFold(k, shuffle=True, random_state=RANDOM_STATE).split(x, y), 1):
        keras.utils.set_random_seed(RANDOM_STATE)
        model = build_transfer(len(labels))
        fit(model, x[tr], y[tr], epochs, batch)
        acc = float((model.predict(x[te], verbose=0).argmax(1) == y[te]).mean())
        scores.append(acc)
        print(f"fold {i}: {acc:.3f}")
        keras.backend.clear_session()
    result = {"k": k, "fold_accuracy": [round(s, 4) for s in scores],
              "mean": round(float(np.mean(scores)), 4), "std": round(float(np.std(scores)), 4)}
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    (MODEL_DIR / "transfer_kfold.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{k}-fold 정확도 평균 {result['mean']:.3f} ± {result['std']:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="재료 사진 분류 CNN 학습")
    parser.add_argument("--arch", choices=sorted(BUILDERS), default="transfer")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--kfold", type=int, default=0, help="0 이면 안 함. 예: 5")
    args = parser.parse_args()
    if args.kfold:
        kfold(args.kfold, args.epochs, args.batch)
    else:
        train_once(args.arch, args.epochs, args.batch)


if __name__ == "__main__":
    main()
