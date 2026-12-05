"""CNN 단독 vs CNN + LLM 정확도 비교 (재료 사진 test 셋). (담당: 강유진)

uv run --group dl python -m vision.eval_hybrid                    # Gemini
uv run --group dl python -m vision.eval_hybrid --backend ollama   # 로컬 gemma3:4b

앱과 같은 규칙으로 나눔
- CNN 이 60% 이상 확신하고, 헷갈리는 묶음(classifier.CONFUSABLE)이 아니면 → CNN 답 그대로
- 아니면 → LLM 이 사진을 직접 보고 재료 목록 중에서 고름 (CNN 후보 3개를 참고로 같이 줌)
test 셋은 train_cnn.py 와 같은 분할 (8:2, random_state=123, stratify)
Gemini 무료 한도 때문에 test 전체가 아니라, CNN F1 이 가장 낮은 WEAK_CLASSES 개 재료의 test 사진을
PER_CLASS 장씩만 씀 (약 50장). 답은 data/models/hybrid_eval.json (ollama 는 hybrid_eval_ollama.json) 에
저장해 두고 다시 돌리면 이어서 함
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import urllib.request
import time

import numpy as np

from core.config import GEMINI_API_KEY, GEMINI_MODEL, OLLAMA_MODEL, OLLAMA_URL
from vision.classifier import BACKGROUND, CONFUSABLE, MIN_CONFIDENCE
from vision.train_cnn import DATASET_DIR, MODEL_DIR, MODEL_PATH, RANDOM_STATE, TEST_SIZE

OUT = MODEL_DIR / "hybrid_eval.json"
BATCH = 1         # 사진 한 장씩 물음
WEAK_CLASSES = 10  # transfer_report.json 에서 F1 가장 낮은 재료 수
PER_CLASS = 5
MODEL = GEMINI_MODEL or "gemini-flash-latest"


def test_split() -> tuple[list, np.ndarray, list[str], np.ndarray]:
    """train_cnn.load_dataset 과 같은 순서로 파일 목록을 만들고 같은 방법으로 test 만 떼어냄."""
    from sklearn.model_selection import train_test_split

    from vision.train_cnn import load_dataset

    x, y, labels = load_dataset()
    paths = [p for label in labels for p in sorted((DATASET_DIR / label).glob("*.jpg"))]
    idx = np.arange(len(y))
    _, te = train_test_split(idx, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y)
    return [paths[i] for i in te], y[te], labels, x[te]


def needs_llm(label: str, prob: float) -> bool:
    return prob < MIN_CONFIDENCE or any(label in g for g in CONFUSABLE)


def _prompt(n_items: int, labels: list[str]) -> str:
    names = [n for n in labels if n != BACKGROUND]
    return (
        f"사진 {n_items}장이 순서대로 있어. 각 사진에 보이는 식재료를 아래 목록에서 하나씩 골라.\n"
        f"목록: {', '.join(names)}\n재료가 안 보이면 \"{BACKGROUND}\".\n"
        "사진마다 분류 모델(CNN)의 후보를 참고로 적어 뒀지만 틀릴 수 있으니 사진을 직접 보고 판단해.\n"
        'JSON 으로만 답해: {"answers": ["재료", ...]} (사진 순서대로, 개수 맞춰서)'
    )


def ask_ollama(items: list[tuple[bytes, str]], labels: list[str]) -> list[str]:
    """ask_gemini 와 같은 질문을 로컬 모델에. 사진은 한 장씩."""
    assert len(items) == 1
    jpeg, cand = items[0]
    body = {
        "model": OLLAMA_MODEL, "stream": False, "format": "json", "options": {"temperature": 0},
        "messages": [{"role": "user", "content": _prompt(1, labels) + f"\n사진 1 (CNN 후보: {cand})",
                      "images": [base64.b64encode(jpeg).decode()]}],
    }
    for attempt in range(3):
        try:
            req = urllib.request.Request(OLLAMA_URL + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                answers = json.loads(json.load(r)["message"]["content"])["answers"]
            return [str(answers[0]).strip()]
        except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
            print(f"  다시 시도 ({e.__class__.__name__}: {str(e)[:80]})", flush=True)
    return [""]  # 끝내 못 받으면 오답 처리


def ask_gemini(items: list[tuple[bytes, str]], labels: list[str]) -> list[str]:
    """사진 여러 장 → 각 사진의 재료 이름 (labels 중 하나)."""
    from google import genai
    from google.genai import errors, types

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = _prompt(len(items), labels)
    parts = [types.Part.from_text(text=prompt)]
    for i, (jpeg, cand) in enumerate(items, 1):
        parts.append(types.Part.from_text(text=f"사진 {i} (CNN 후보: {cand})"))
        parts.append(types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"))
    config = types.GenerateContentConfig(response_mime_type="application/json", temperature=0)
    for attempt in range(6):
        try:
            res = client.models.generate_content(model=MODEL, contents=parts, config=config)
            answers = json.loads(res.text)["answers"]
            if len(answers) != len(items):
                raise ValueError(f"답 {len(answers)}개, 사진 {len(items)}장")
            return [str(a).strip() for a in answers]
        except (errors.APIError, ValueError, KeyError, json.JSONDecodeError) as e:
            wait = 20 * (attempt + 1)
            print(f"  다시 시도 ({e.__class__.__name__}: {str(e)[:80]}) {wait}초 뒤", flush=True)
            time.sleep(wait)
    raise RuntimeError("Gemini 응답 실패")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["gemini", "ollama"], default="gemini")
    backend = parser.parse_args().backend
    out = OUT if backend == "gemini" else MODEL_DIR / "hybrid_eval_ollama.json"
    ask = ask_gemini if backend == "gemini" else ask_ollama
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    import keras

    paths, y, labels, x = test_split()
    # CNN 이 못 맞힌 재료 위주로 몇십 장만
    per_class = json.loads((MODEL_DIR / "transfer_report.json").read_text(encoding="utf-8"))["per_class"]
    weak = sorted((n for n in labels if n != BACKGROUND), key=lambda n: per_class[n]["f1-score"])[:WEAK_CLASSES]
    pick = [i for n in weak for i in [j for j in range(len(y)) if labels[y[j]] == n][:PER_CLASS]]
    paths, y, x = [paths[i] for i in pick], y[pick], x[pick]
    print(f"F1 낮은 재료 {len(weak)}가지: {', '.join(weak)} / 사진 {len(y)}장", flush=True)

    probs = keras.models.load_model(MODEL_PATH).predict(x, verbose=0)
    cnn = probs.argmax(1)
    defer = [needs_llm(labels[cnn[i]], float(probs[i, cnn[i]])) for i in range(len(y))]

    done: dict[str, str] = json.loads(out.read_text(encoding="utf-8"))["gemini"] if out.exists() else {}
    todo = [i for i in range(len(y)) if defer[i] and str(paths[i]) not in done]
    print(f"test {len(y)}장 중 LLM({backend}) 에 넘길 사진 {sum(defer)}장 (남은 것 {len(todo)}장)", flush=True)

    for k in range(0, len(todo), BATCH):
        chunk = todo[k : k + BATCH]
        items = []
        for i in chunk:
            top = probs[i].argsort()[::-1][:3]
            items.append((paths[i].read_bytes(), ", ".join(f"{labels[j]} {probs[i, j]:.0%}" for j in top)))
        for i, a in zip(chunk, ask(items, labels)):
            done[str(paths[i])] = a
        out.write_text(json.dumps({"gemini": done}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {min(k + BATCH, len(todo))}/{len(todo)}", flush=True)
        if backend == "gemini":
            time.sleep(4)  # 분당 요청 한도

    right = cnn == y
    llm_right = np.array([done[str(paths[i])] == labels[y[i]] if defer[i] else False for i in range(len(y))])
    d = np.array(defer)
    final = np.where(d, llm_right, right)
    result = {
        "backend": backend if backend == "gemini" else f"ollama:{OLLAMA_MODEL}",
        "weak_classes": weak,
        "n_test": int(len(y)),
        "cnn_accuracy": round(float(right.mean()), 4),
        "cnn_kept": {"n": int((~d).sum()), "accuracy": round(float(right[~d].mean()), 4)},
        "deferred": {"n": int(d.sum()), "cnn_accuracy": round(float(right[d].mean()), 4),
                     "llm_accuracy": round(float(llm_right[d].mean()), 4)},
        "hybrid_accuracy": round(float(final.mean()), 4),
        "gemini": done,
    }
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "gemini"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
