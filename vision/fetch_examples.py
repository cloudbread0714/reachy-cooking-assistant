"""CNN 예시 학습 데이터: Wikimedia Commons 사진 받기 + CLIP 으로 엉뚱한 사진 거르기. (담당: 강유진)

웹캠으로 직접 찍기(vision/collect.py) 전에 파이프라인을 돌려보는 용도.
uv run --group dl python -m vision.fetch_examples            # 재료 60가지 + 배경, 클래스당 120장 받고 거름

1. Commons 검색으로 클래스당 PER_CLASS 장 (330px 썸네일, Commons 표준 크기라 캐시돼서 덜 막힘) → data/vision_dataset_raw/
2. CLIP(clip-ViT-B-32) 제로샷: 그 클래스 문장 vs 방해 문장(사람, 마트 진열대, 그림, 완성 요리 등)으로
   그 클래스 확률이 0.5 넘는 사진만 남김
   (다른 재료 문장끼리는 경쟁 안 시킴. 양배추-배추, 소고기-돼지고기처럼 CLIP 도 헷갈리는 쌍에서
    맞는 사진까지 버려지기 때문. 이 필터는 관련 없는 사진을 빼는 용도)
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
UA = "ingredient-cnn-example/0.2 (educational)"

# 클래스 → (Commons 검색어들, CLIP 문장). 주방에서 자주 쓰는 재료 60가지 + 배경
CLASSES = {
    # 처음 5가지
    "간장": (["soy sauce bottle", "soy sauce", "shoyu"], "a photo of a bottle of soy sauce"),
    "두부": (["tofu block", "tofu", "firm tofu"], "a photo of a block of white tofu"),
    "대파": (["welsh onion", "green onion", "scallion leek"], "a photo of green onions (scallions)"),
    "우유": (["milk carton", "milk bottle", "glass of milk"], "a photo of a milk carton or milk bottle"),
    "계란": (["chicken eggs", "egg carton", "raw eggs"], "a photo of chicken eggs"),
    # 채소
    "양파": (["onion bulb", "onions", "yellow onion"], "a photo of onions"),
    "당근": (["carrot", "carrots vegetable"], "a photo of carrots"),
    "감자": (["potato tuber", "potatoes"], "a photo of raw potatoes"),
    "고구마": (["sweet potato", "sweet potatoes"], "a photo of sweet potatoes"),
    "마늘": (["garlic bulb", "garlic cloves"], "a photo of garlic"),
    "청양고추": (["green chili pepper", "green chilli", "korean green pepper"], "a photo of green chili peppers"),
    "버섯": (["mushrooms food", "shiitake", "button mushroom"], "a photo of mushrooms"),
    "양배추": (["cabbage head", "green cabbage"], "a photo of a head of cabbage"),
    "애호박": (["zucchini", "courgette"], "a photo of a zucchini"),
    "시금치": (["spinach leaves", "spinach vegetable"], "a photo of fresh spinach"),
    "오이": (["cucumber", "cucumbers"], "a photo of cucumbers"),
    "콩나물": (["soybean sprouts", "bean sprouts"], "a photo of bean sprouts"),
    "상추": (["lettuce leaves", "leaf lettuce"], "a photo of lettuce leaves"),
    "깻잎": (["perilla leaves", "perilla frutescens leaf"], "a photo of perilla leaves"),
    "토마토": (["tomato", "tomatoes"], "a photo of tomatoes"),
    "방울토마토": (["cherry tomatoes", "cherry tomato"], "a photo of cherry tomatoes"),
    "파프리카": (["bell pepper", "paprika vegetable", "red bell pepper"], "a photo of bell peppers"),
    "옥수수": (["corn cob", "maize ear", "sweet corn"], "a photo of corn on the cob"),
    "브로콜리": (["broccoli"], "a photo of broccoli"),
    "무": (["daikon radish", "white radish", "korean radish"], "a photo of a white daikon radish"),
    "배추": (["napa cabbage", "chinese cabbage"], "a photo of napa cabbage"),
    "가지": (["eggplant", "aubergine"], "a photo of eggplants"),
    # 고기, 해산물, 가공육
    "돼지고기": (["raw pork", "pork belly", "pork meat"], "a photo of raw pork meat"),
    "소고기": (["raw beef", "beef steak raw", "beef meat"], "a photo of raw beef"),
    "닭고기": (["raw chicken meat", "chicken thighs raw", "whole raw chicken"], "a photo of raw chicken meat"),
    "새우": (["shrimp", "prawns raw"], "a photo of shrimp"),
    "오징어": (["squid food", "squid"], "a photo of a squid"),
    "바지락": (["clams", "manila clam"], "a photo of clams"),
    "멸치": (["dried anchovies", "anchovy dried"], "a photo of dried anchovies"),
    "햄": (["ham slices", "sliced ham"], "a photo of sliced ham"),
    "베이컨": (["bacon", "bacon strips"], "a photo of bacon strips"),
    "소시지": (["sausages", "sausage"], "a photo of sausages"),
    "스팸": (["spam luncheon meat", "luncheon meat"], "a photo of a can of luncheon meat"),
    "참치캔": (["canned tuna", "tuna can"], "a photo of a can of tuna"),
    "어묵": (["fish cake", "eomuk", "odeng"], "a photo of korean fish cakes"),
    # 밥, 면, 빵
    "밥": (["cooked rice", "bowl of rice", "steamed rice"], "a photo of a bowl of cooked white rice"),
    "라면": (["instant noodles", "ramyeon package", "instant ramen"], "a photo of instant ramen noodles"),
    "떡": (["garaetteok", "korean rice cake", "tteok"], "a photo of korean rice cakes"),
    "파스타면": (["spaghetti dry", "dried pasta", "spaghetti"], "a photo of dry spaghetti pasta"),
    "소면": (["somen noodles", "thin wheat noodles"], "a photo of thin white wheat noodles"),
    "식빵": (["sliced bread", "white bread loaf"], "a photo of sliced white bread"),
    "당면": (["glass noodles", "sweet potato noodles", "cellophane noodles"], "a photo of glass noodles"),
    # 유제품
    "치즈": (["cheese", "sliced cheese", "cheddar cheese"], "a photo of cheese"),
    "버터": (["butter block", "butter"], "a photo of a block of butter"),
    # 양념, 저장 식품
    "김치": (["kimchi", "baechu kimchi"], "a photo of kimchi"),
    "김": (["gim seaweed", "nori sheets", "laver seaweed"], "a photo of dried seaweed sheets (nori)"),
    "미역": (["wakame", "dried seaweed miyeok"], "a photo of wakame seaweed"),
    "고춧가루": (["gochugaru", "red pepper powder", "chili powder"], "a photo of red chili pepper powder"),
    "된장": (["doenjang", "soybean paste"], "a photo of korean soybean paste"),
    "고추장": (["gochujang", "red pepper paste"], "a photo of korean red chili paste"),
    "케첩": (["ketchup bottle", "tomato ketchup"], "a photo of a ketchup bottle"),
    "마요네즈": (["mayonnaise", "mayonnaise jar"], "a photo of mayonnaise"),
    # 과일, 기타
    "바나나": (["banana", "bananas"], "a photo of bananas"),
    "사과": (["apple fruit", "red apples"], "a photo of apples"),
    "꿀": (["honey jar", "honey"], "a photo of a jar of honey"),
    # 배경
    "없음": (["empty kitchen counter", "kitchen countertop", "empty wooden table"],
             "a photo of an empty kitchen counter or table with nothing on it"),
}
DISTRACTORS = [
    "a photo of people", "a photo of a store shelf full of products", "a painting",
    "a photo of a cooked dish of food", "a photo of a building or landscape",
    "a diagram or illustration", "a photo of an animal",
]
MIN_PROB = 0.5


def _fetch(url: str, tries: int = 6) -> bytes:
    """429(요청 너무 많음)면 기다렸다가 다시 시도. Retry-After 가 있으면 그만큼 기다림."""
    import urllib.error

    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == tries - 1:
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(float(wait) if wait and wait.isdigit() else 5 * 2 ** i)
    raise RuntimeError("unreachable")


def _get(params: dict) -> dict:
    return json.loads(_fetch(API + "?" + urllib.parse.urlencode({**params, "format": "json"})))


def download(per_class: int) -> None:
    # 동시에 받으면 Commons 가 429 로 막아서 한 클래스씩 차례로 받음
    for label, (queries, _) in CLASSES.items():
        try:
            _download_class(label, queries, per_class)
        except Exception as e:  # 한 클래스 실패해도 나머지는 계속
            print(f"{label}: 받기 실패 ({e})", flush=True)


def _download_class(label: str, queries: list[str], per_class: int) -> None:
    out = RAW_DIR / label
    out.mkdir(parents=True, exist_ok=True)
    if len(list(out.glob("*.jpg"))) >= per_class:  # 이미 받은 클래스는 건너뜀
        print(f"{label}: 이미 있음", flush=True)
        return
    seen: set[str] = set()
    n = 0
    for q in queries:
        offset = 0
        while n < per_class and offset < 300:
            res = _get({"action": "query", "generator": "search", "gsrsearch": f"{q} filetype:bitmap",
                        "gsrnamespace": 6, "gsrlimit": 50, "gsroffset": offset,
                        "prop": "imageinfo", "iiprop": "url|mime", "iiurlwidth": 330})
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
                    (out / f"{n:04d}.jpg").write_bytes(_fetch(url))
                    n += 1
                except Exception:
                    continue
                time.sleep(0.2)
                if n >= per_class:
                    break
            offset += 50
        if n >= per_class:
            break
    print(f"{label}: {n}장 받음", flush=True)


REVIEW_PATH = Path(__file__).with_name("review.json")


def load_review() -> dict:
    """사람이 직접 보고 뺀 사진 목록. CLIP 이 남겨도 재료가 아닌 사진(붕어빵, 닭 인형 등)이 많았음."""
    if not REVIEW_PATH.exists():
        return {"dropped_classes": [], "rejected": {}}
    return json.loads(REVIEW_PATH.read_text(encoding="utf-8"))


def clip_filter() -> None:
    from PIL import Image
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("clip-ViT-B-32")
    import torch

    review = load_review()
    labels = list(CLASSES)
    classes = model.encode([CLASSES[l][1] for l in labels], convert_to_tensor=True, normalize_embeddings=True)
    distractors = model.encode(DISTRACTORS, convert_to_tensor=True, normalize_embeddings=True)
    for i, label in enumerate(labels):
        if label in review["dropped_classes"]:  # 깨끗한 사진이 15장도 안 남은 재료는 CNN 에서 뺌 (LLM 이 판단)
            print(f"{label}: 직접 확인 후 뺀 재료", flush=True)
            continue
        rejected = set(review["rejected"].get(label, []))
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
            texts = torch.cat([classes[i : i + 1], distractors])  # 0번이 이 클래스
            probs = (100 * emb @ texts.T).softmax(-1).cpu().numpy()
            for f, p in zip(files, probs):
                if p[0] > MIN_PROB and f"web_{f.name}" not in rejected:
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
