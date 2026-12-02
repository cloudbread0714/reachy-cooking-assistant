"""발표·시연 직전 냉장고 및 취향 초기 데이터 세팅 스크립트."""

import json
from datetime import date, timedelta
from pathlib import Path

today = date.today()

# 시연에서 실제 조리를 시작할 '프렌치 토스트' 필수 재료 자동 확보
ft_path = Path("data/recipes/french-toast.json")
ft_required = json.loads(ft_path.read_text(encoding="utf-8")).get("ingredients", []) if ft_path.exists() else []

demo_items = [
    {"name": "두부", "expiry": (today + timedelta(days=2)).isoformat()},     # 3일 이내 임박 (FEFO 1순위)
    {"name": "돼지고기", "expiry": (today + timedelta(days=5)).isoformat()},
    {"name": "김치", "expiry": (today + timedelta(days=7)).isoformat()},
    {"name": "두부", "expiry": (today + timedelta(days=10)).isoformat()},    # 중복 입고 우선순위 비교용
]

existing_names = {item["name"] for item in demo_items}
for req in ft_required:
    if req not in existing_names:
        demo_items.append({"name": req, "expiry": (today + timedelta(days=5)).isoformat()})
        existing_names.add(req)

ing_path = Path("data/ingredients.json")
ing_path.parent.mkdir(parents=True, exist_ok=True)
ing_path.write_text(json.dumps(demo_items, ensure_ascii=False, indent=2), encoding="utf-8")

pref_path = Path("data/settings.json")
if pref_path.exists():
    pref_path.unlink()

print("✅ 시연용 냉장고 & 취향 초기화 완료 (프렌치 토스트 필수 재료 포함):")
for item in demo_items:
    print(f"  - {item['name']} (소비기한: {item['expiry']})")
