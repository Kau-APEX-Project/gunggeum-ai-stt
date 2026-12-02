"""평가 문장 만들기의 바탕: 해설 300문장을 위치로 나눠 '지시문 다듬기용'과 '채점용'으로 가른다.
채점용 위치의 문장(과 그 변형·새 문장)은 지시문을 다듬을 때 보지 않고, 마지막 채점에 한 번만 쓴다.
  python translate_general/make_src.py  →  translate_general/src300.jsonl, split.json
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import translate_terms_eval as T  # noqa: E402

SCORE_LOCATIONS = ["경회루", "건청궁", "태원전", "흠경각", "수정전", "동궁전", "소주방", "집옥재", "강녕전", "기별청"]

items = T.load_items()
locs = sorted({x["location"] for x in items})
assert all(l in locs for l in SCORE_LOCATIONS)
with (HERE / "src300.jsonl").open("w", encoding="utf-8") as f:
    for x in items:
        side = "score" if x["location"] in SCORE_LOCATIONS else "tune"
        f.write(json.dumps({"id": x["id"], "location": x["location"], "side": side, "text": x["text"]}, ensure_ascii=False) + "\n")
split = {"score": SCORE_LOCATIONS, "tune": [l for l in locs if l not in SCORE_LOCATIONS]}
(HERE / "split.json").write_text(json.dumps(split, ensure_ascii=False, indent=1), encoding="utf-8")
n = sum(1 for x in items if x["location"] in SCORE_LOCATIONS)
print(f"위치 {len(locs)}곳 중 채점용 {len(SCORE_LOCATIONS)}곳, 문장 {n}개 / 다듬기용 {len(items) - n}개")
