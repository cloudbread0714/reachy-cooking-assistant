"""rag/embedding.py 의미 검색 테스트. 실제 모델 대신 가짜 유사도로 빠르게 확인."""

from __future__ import annotations

import pytest

from rag import embedding, search


def _fake_sims(table: dict[str, float]):
    return lambda query, recipes: {r["name"]: table.get(r["name"], 0.3) for r in recipes}


def test_semantic_score_floor_and_cap() -> None:
    assert embedding.semantic_score(0.40) == 0.0  # 관련 없음
    assert embedding.semantic_score(embedding.SIM_FULL) == embedding.SEMANTIC_WEIGHT
    assert embedding.semantic_score(0.99) == embedding.SEMANTIC_WEIGHT  # 상한
    assert 0.0 < embedding.semantic_score(0.60) < embedding.SEMANTIC_WEIGHT


def test_semantic_rescues_query_keywords_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    # "해장" 은 키워드 사전에 없음 → 예전엔 결과 0개. 의미 유사도가 높은 콩나물국이 나와야 함
    monkeypatch.setattr(embedding, "similarities", _fake_sims({"콩나물국": 0.70}))
    results = search.search_recipes(["콩나물", "대파", "계란"], query="해장할 만한 거", top_k=3)
    assert [r["name"] for r in results][:1] == ["콩나물국"]


def test_semantic_off_keeps_keyword_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embedding, "similarities", lambda q, r: {})
    results = search.search_recipes(["콩나물", "대파", "계란"], query="해장할 만한 거", top_k=3)
    assert results == []


def test_semantic_cannot_revive_negated_recipes(monkeypatch: pytest.MonkeyPatch) -> None:
    # "안 매운 거" 에서 매운 태그 레시피는 의미 유사도가 높아도 빠져야 함
    monkeypatch.setattr(embedding, "similarities", _fake_sims({"떡볶이": 0.95, "김치찌개": 0.95}))
    results = search.search_recipes(["떡", "김치", "두부", "계란", "대파"], query="안 매운 거", top_k=5)
    names = [r["name"] for r in results]
    assert "떡볶이" not in names and "김치찌개" not in names


def test_similarities_disabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_SEMANTIC", "0")
    assert embedding.similarities("두부 요리", search.load_recipes()) == {}
