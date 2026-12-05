"""레시피 의미 검색: 문장 임베딩(ko-sbert) + 벡터 DB(Chroma). (담당: 강유진)

키워드 검색(rag/search.py)이 못 잡는 표현을 보완함. 예: "해장할 만한 거" → 콩나물국
- 레시피 한 개 = 문서 한 개 ("이름. 태그. 재료: ...")
- 임베딩 모델: jhgan/ko-sbert-multitask (수업 12장 문장 임베딩 실습 모델)
- 벡터 DB: Chroma, 코사인 거리. data/vector_db 에 저장해서 다음 실행 땐 다시 안 만듦
- 레시피 파일이 바뀌면 해시가 달라져서 자동으로 다시 만듦

라이브러리(uv sync --group dl)가 없거나 모델 로딩에 실패하면 빈 결과 → 키워드 검색만 씀.
RAG_SEMANTIC=0 이면 아예 안 씀.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from typing import Any

from core.config import DATA_DIR

MODEL_NAME = "jhgan/ko-sbert-multitask"
DB_DIR = DATA_DIR / "vector_db"
COLLECTION = "recipes"

# 유사도 → 0~1 점수. 평균 유사도가 0.4 정도라 0.5 아래는 "관련 없음"으로 봄 (실험값)
SIM_FLOOR = 0.50
SIM_FULL = 0.75
# 키워드 점수보다 낮게 반영: 의미 점수만으로는 최대 0.6
SEMANTIC_WEIGHT = 0.6

log = logging.getLogger(__name__)
_lock = threading.Lock()
_model: Any = None
_collection: Any = None
_failed = False


def enabled() -> bool:
    return os.getenv("RAG_SEMANTIC", "1") != "0" and not _failed


def recipe_document(recipe: dict[str, Any]) -> str:
    """임베딩할 문장. 조리 단계까지 넣으면 "국물" → 떡볶이처럼 오히려 틀려서 뺌 (실험 결과)."""
    tags = " ".join(str(t) for t in recipe.get("tags", []))
    items = [str(i) for i in recipe.get("ingredients", []) + recipe.get("optional", [])]
    return f"{recipe['name']}. {tags}. 재료: {', '.join(items)}"


def _fingerprint(recipes: list[dict[str, Any]]) -> str:
    docs = sorted(f"{r['name']}|{recipe_document(r)}" for r in recipes)
    return hashlib.sha1(json.dumps([MODEL_NAME, docs], ensure_ascii=False).encode()).hexdigest()


def _load_model() -> Any:
    global _model
    if _model is None:
        # 시연 터미널에 진행 막대·경고가 찍히지 않게
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
        os.environ.setdefault("TORCH_CPP_LOG_LEVEL", "ERROR")
        logging.getLogger("torch.distributed.elastic.multiprocessing.redirects").setLevel(logging.ERROR)
        # 한 번 받아 둔 모델이면 오프라인 모드: 인터넷 확인 안 함 (시연장 와이파이 대비, HF 경고도 안 뜸)
        # 처음이면 그냥 다운로드 (약 440MB). HF 라이브러리를 import 하기 전에 정해야 적용됨
        if _model_cached():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer
        from transformers.utils import logging as hf_logging

        hf_logging.disable_progress_bar()
        from huggingface_hub.utils import logging as hub_logging

        hub_logging.set_verbosity_error()  # 오프라인일 때 "Hub 연결 안 됨" 안내 숨김
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def _model_cached() -> bool:
    hub = os.getenv("HF_HUB_CACHE") or os.path.join(
        os.getenv("HF_HOME") or os.path.expanduser("~/.cache/huggingface"), "hub"
    )
    return os.path.isdir(os.path.join(hub, "models--" + MODEL_NAME.replace("/", "--"), "snapshots"))


def _embed(texts: list[str]) -> list[list[float]]:
    return _load_model().encode(texts, normalize_embeddings=True).tolist()


def _get_collection(recipes: list[dict[str, Any]]) -> Any:
    """Chroma 컬렉션. 레시피가 바뀌었으면 지우고 다시 만듦."""
    global _collection
    import chromadb

    fp = _fingerprint(recipes)
    if _collection is not None and _collection.metadata.get("fingerprint") == fp:
        return _collection

    client = chromadb.PersistentClient(path=str(DB_DIR))
    try:
        col = client.get_collection(COLLECTION)
        # fingerprint 는 다 넣은 뒤에만 기록됨. 개수까지 맞아야 완성된 캐시로 봄
        if col.metadata.get("fingerprint") == fp and col.count() == len(recipes):
            _collection = col
            return col
        client.delete_collection(COLLECTION)
    except Exception:  # 처음이라 컬렉션 없음
        pass

    # 모델 다운로드가 실패해도 빈 컬렉션이 안 남게 임베딩부터
    docs = [recipe_document(r) for r in recipes]
    embeddings = _embed(docs)
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    try:
        col.add(ids=[r["name"] for r in recipes], documents=docs, embeddings=embeddings)
        col.modify(metadata={"fingerprint": fp})  # 거리 함수는 생성 때 정해져서 유지됨
    except Exception:
        client.delete_collection(COLLECTION)  # 반쯤 만든 컬렉션은 지움
        raise
    _collection = col
    return col


def similarities(query: str, recipes: list[dict[str, Any]]) -> dict[str, float]:
    """레시피 이름 → 질의와의 코사인 유사도. 못 쓰는 상황이면 {}."""
    global _failed
    if not enabled() or not query.strip() or not recipes:
        return {}
    try:
        # 백그라운드 준비(warm_up) 중이면 기다리지 않고 키워드 검색만 쓰게 빈 결과
        if not _lock.acquire(blocking=False):
            log.info("의미 검색 준비 중 → 이번엔 키워드 검색만 사용")
            return {}
        try:
            col = _get_collection(recipes)
            res = col.query(query_embeddings=_embed([query]), n_results=len(recipes))
        finally:
            _lock.release()
        # Chroma 코사인 거리 = 1 - 유사도
        return {name: 1.0 - dist for name, dist in zip(res["ids"][0], res["distances"][0])}
    except ImportError:
        _failed = True
        log.info("의미 검색 라이브러리 없음 → 키워드 검색만 사용 (uv sync --group dl)")
    except Exception as e:  # 모델 다운로드 실패 등. 시연 중에 죽으면 안 됨
        _failed = True
        log.warning("의미 검색 끔: %s", e)
    return {}


def semantic_score(similarity: float) -> float:
    """유사도 → 키워드 점수와 섞을 0~SEMANTIC_WEIGHT 점수."""
    ratio = (similarity - SIM_FLOOR) / (SIM_FULL - SIM_FLOOR)
    return round(SEMANTIC_WEIGHT * min(1.0, max(0.0, ratio)), 4)


def warm_up() -> None:
    """프로그램 시작할 때 백그라운드로 미리 모델·DB 로딩 (첫 질문이 느려지지 않게)."""
    if not enabled():
        return

    def _run() -> None:
        from rag.search import load_recipes

        similarities("요리", load_recipes())

    threading.Thread(target=_run, daemon=True).start()
