"""레시피 검색 평가: 키워드만 vs 키워드+의미(임베딩) 하이브리드. (담당: 강유진)

uv run --group dl python -m rag.eval_semantic

- 질의마다 정답 레시피 묶음을 사람이 정해 둠 (아래 CASES)
- 냉장고엔 모든 재료가 있다고 보고 질의만으로 순위를 매김
- 지표: Hit@3 (상위 3개 안에 정답 하나라도), Precision@3, MRR (첫 정답 순위의 역수 평균), 결과 0개 질의 수
"""

from __future__ import annotations

from rag import embedding, search

# (질의, 정답 레시피들). 앞쪽은 태그·이름에 그대로 있는 말, 뒤쪽은 다른 표현으로 바꾼 말
CASES: list[tuple[str, set[str]]] = [
    ("매운 거", {"비빔국수", "부대찌개", "닭볶음탕", "닭갈비", "제육볶음", "김치찌개", "마파두부", "라볶이", "순두부찌개", "떡볶이"}),
    ("두부 요리", {"두부조림", "마파두부", "순두부찌개", "된장찌개"}),
    ("면 요리", {"알리오 올리오", "비빔국수", "크림 파스타", "잔치국수", "라면", "토마토 파스타"}),
    ("고기 요리", {"소불고기", "닭볶음탕", "닭갈비", "제육볶음"}),
    ("파스타", {"알리오 올리오", "크림 파스타", "토마토 파스타"}),
    ("비 오는 날 먹을 거", {"김치전", "파전"}),
    ("자취생 요리", {"부대찌개", "계란볶음밥", "계란국", "김치볶음밥", "라볶이", "라면", "참치마요덮밥"}),
    ("해장할 만한 거", {"콩나물국"}),
    ("국물 있는 거", {"부대찌개", "된장찌개", "계란국", "김치찌개", "콩나물국", "미역국", "순두부찌개", "라면", "잔치국수"}),
    ("생일에 먹는 거", {"미역국"}),
    ("애들이 좋아할 만한 거", {"카레라이스", "오므라이스"}),
    ("도시락 싸기 좋은 거", {"어묵볶음", "김밥", "감자 샐러드"}),
    ("달달한 간식", {"호떡", "프렌치토스트", "바나나 팬케이크"}),
    ("살 빠지는 음식", {"닭가슴살 샐러드", "바나나 팬케이크"}),
    ("몸에 좋은 한 끼", {"비빔밥", "닭가슴살 샐러드", "토마토 계란볶음"}),
    ("일본식 덮밥", {"규동", "오야코동"}),
    ("중국 음식", {"계란볶음밥", "마파두부", "토마토 계란볶음"}),
    ("잔칫날 음식", {"잔치국수", "잡채"}),
    ("밥반찬", {"두부조림", "어묵볶음", "감자조림", "계란찜", "계란말이", "감자 샐러드"}),
    ("여름에 시원하게 먹을 거", {"비빔국수", "콩나물국"}),
]


def _fridge() -> list[str]:
    items: set[str] = set()
    for r in search.load_recipes():
        items.update(r.get("ingredients", []))
        items.update(r.get("optional", []))
    return sorted(items)


def evaluate(use_semantic: bool) -> dict[str, float]:
    original = embedding.similarities
    if not use_semantic:
        embedding.similarities = lambda query, recipes: {}  # type: ignore[assignment]
    try:
        fridge = _fridge()
        hits = prec = rr = 0.0
        empty = 0
        rows = []
        for query, answers in CASES:
            names = [r["name"] for r in search.search_recipes(fridge, query=query, top_k=3)]
            first = next((i for i, n in enumerate(names) if n in answers), None)
            hits += first is not None
            prec += sum(n in answers for n in names) / 3
            rr += 1 / (first + 1) if first is not None else 0.0
            empty += not names
            rows.append((query, names, first is not None))
    finally:
        embedding.similarities = original  # type: ignore[assignment]

    n = len(CASES)
    for query, names, ok in rows:
        print(f"  {'O' if ok else 'X'} {query:16s} → {', '.join(names) or '(결과 없음)'}")
    return {"Hit@3": hits / n, "Precision@3": prec / n, "MRR": rr / n, "결과 없음": empty}


def main() -> None:
    print("[키워드만]")
    kw = evaluate(use_semantic=False)
    print("\n[키워드 + 의미 검색]")
    hy = evaluate(use_semantic=True)
    if not embedding.enabled():
        print("\n의미 검색을 못 씀 (uv sync --group dl 확인). 두 결과가 같음")
    print(f"\n{'지표':12s} {'키워드':>8s} {'하이브리드':>10s}")
    for k in kw:
        print(f"{k:12s} {kw[k]:8.2f} {hy[k]:10.2f}")


if __name__ == "__main__":
    main()
