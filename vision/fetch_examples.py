"""CNN 예시 학습 데이터: Wikimedia Commons 사진 받기 + CLIP 으로 엉뚱한 사진 거르기. (담당: 강유진)

웹캠으로 직접 찍기(vision/collect.py) 전에 파이프라인을 돌려보는 용도.
uv run --group dl python -m vision.fetch_examples            # 클래스당 120장 받고 거름

1. Commons 검색으로 클래스당 PER_CLASS 장 (320px 썸네일) → data/vision_dataset_raw/
2. CLIP(clip-ViT-B-32) 제로샷: 그 클래스 문장이 1등이고 확률 0.5 넘는 사진만 남김
   (사람, 마트 진열대, 그림, 완성 요리 같은 방해 문장도 같이 넣어서 걸러냄)
   → data/vision_dataset/ (train_cnn.py 가 읽는 곳)
사진 저작권은 각 Commons 파일 라이선스를 따름. 수업 과제 학습용으로만 쓰고 커밋 안 함.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

from core.config import DATA_DIR
from vision.collect import DATASET_DIR

RAW_DIR = DATA_DIR / "vision_dataset_raw"
API = "https://commons.wikimedia.org/w/api.php"
UA = "ingredient-cnn-example/0.1 (educational)"

# 클래스 → (Commons 검색어들, CLIP 문장)
CLASSES = {
    "간장": (["soy sauce bottle", "soy sauce", "shoyu"], "a photo of a bottle of soy sauce"),
    "두부": (["tofu block", "tofu", "firm tofu"], "a photo of a block of white tofu"),
    "대파": (["welsh onion", "green onion", "scallion leek"], "a photo of green onions (scallions)"),
    "우유": (["milk carton", "milk bottle", "glass of milk"], "a photo of a milk carton or milk bottle"),
    "계란": (["chicken eggs", "egg carton", "raw eggs"], "a photo of chicken eggs"),
    "없음": (["empty kitchen counter", "kitchen countertop", "empty wooden table"],
             "a photo of an empty kitchen counter or table with nothing on it"),
}
DISTRACTORS = [
    "a photo of people", "a photo of a store shelf full of products", "a painting",
    "a photo of a cooked dish of food", "a photo of a building or landscape",
    "a diagram or illustration", "a photo of an animal",
]
MIN_PROB = 0.5


def _get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
        return json.load(r)


def download(per_class: int) -> None:
    for label, (queries, _) in CLASSES.items():
        out = RAW_DIR / label
        out.mkdir(parents=True, exist_ok=True)
        seen: set[str] = set()
        n = 0
        for q in queries:
            offset = 0
            while n < per_class and offset < 300:
                res = _get({"action": "query", "generator": "search", "gsrsearch": f"{q} filetype:bitmap",
                            "gsrnamespace": 6, "gsrlimit": 50, "gsroffset": offset,
                            "prop": "imageinfo", "iiprop": "url|mime", "iiurlwidth": 320})
                pages = res.get("query", {}).get("pages", {})
                if not pages:
                    break
                for p in pages.values():
                    info = (p.get("imageinfo") or [{}])[0]
                    url = info.get("thumburl")
                    if not url or p["title"] in seen or info.get("mime") not in ("image/jpeg", "image/png"):
                        continue
                    seen.add(p["title"])
                    try:
                        req = urllib.request.Request(url, headers={"User-Agent": UA})
                        (out / f"{n:04d}.jpg").write_bytes(urllib.request.urlopen(req, timeout=30).read())
                        n += 1
                    except Exception:
                        continue
                    time.sleep(0.05)
                    if n >= per_class:
                        break
                offset += 50
            if n >= per_class:
                break
        print(f"{label}: {n}장 받음", flush=True)


def clip_filter() -> None:
    from PIL import Image
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("clip-ViT-B-32")
    labels = list(CLASSES)
    texts = model.encode([CLASSES[l][1] for l in labels] + DISTRACTORS,
                         convert_to_tensor=True, normalize_embeddings=True)
    for i, label in enumerate(labels):
        files, images = [], []
        for f in sorted((RAW_DIR / label).glob("*.jpg")):
            try:
                images.append(Image.open(f).convert("RGB"))
                files.append(f)
            except Exception:
                pass
        out = DATASET_DIR / label
        out.mkdir(parents=True, exist_ok=True)
        keep: set[str] = set()
        if files:
            emb = model.encode(images, convert_to_tensor=True, normalize_embeddings=True, batch_size=32)
            probs = (100 * emb @ texts.T).softmax(-1).cpu().numpy()
            for f, p in zip(files, probs):
                if p.argmax() == i and p[i] > MIN_PROB:
                    shutil.copy(f, out / f"web_{f.name}")
                    keep.add(f"web_{f.name}")
        removed = remove_stale(out, keep)
        print(f"{label}: {len(files)}장 → {len(keep)}장 남김 (예전 복사본 {removed}장 지움)", flush=True)


def remove_stale(out: Path, keep: set[str]) -> int:
    """이번에 안 남긴 web_ 복사본 지움. 직접 찍은 사진(web_ 아닌 것)은 그대로 둠."""
    removed = 0
    for f in out.glob("web_*"):
        if f.name not in keep:
            f.unlink()
            removed += 1
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description="CNN 예시 데이터 (Wikimedia Commons + CLIP 필터)")
    parser.add_argument("--per-class", type=int, default=120)
    parser.add_argument("--skip-download", action="store_true", help="이미 받은 사진으로 거르기만")
    args = parser.parse_args()
    if not args.skip_download:
        download(args.per_class)
    clip_filter()


if __name__ == "__main__":
    main()
