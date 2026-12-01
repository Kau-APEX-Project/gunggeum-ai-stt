"""일반화 확인(gen_test.py) 채점 집계 → results/gen_test_summary.md (과금 없음)

  judge_gen/in_{en,th}.jsonl : 두 번역이 다른 문장만, A·B 순서는 문장마다 무작위 (seed 20261202)
  judge_gen/key.jsonl        : 문장마다 A 가 지금 서비스(now)인지 Luna 번역(new)인지
  judge_gen/out_{en,th}.jsonl: Sonnet 채점 (judge_gen/RUBRIC.md, 해설 300문장 채점과 같은 기준)
"""
import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RANK = {"맞음": 2, "조금 어긋남": 1, "틀림": 0}
TYPES = ["짜임뒤엉킴", "같은소리다른뜻", "동사용어깨짐", "언어섞임", "이름을일상어로", "이름표기틀림"]


def load(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def main():
    key = {(k["id"], k["lang"]): k["A"] for k in load(HERE / "judge_gen/key.jsonl")}
    rows = {(r["id"], r["lang"]): r for r in load(HERE / "results/gen_test.jsonl")}
    md = ["# 일반화 확인: 지금 서비스 대 Luna 번역 (채점용 107문장)", ""]
    for lang, name in (("en", "영어"), ("th", "태국어")):
        out = load(HERE / f"judge_gen/out_{lang}.jsonl")
        ins = load(HERE / f"judge_gen/in_{lang}.jsonl")
        assert [o["id"] for o in out] == [i["id"] for i in ins], f"{lang} 채점 줄이 입력과 다름"
        mine = [r for r in rows.values() if r["lang"] == lang]
        fb = [r for r in mine if r["fell_back"]]
        slow = sum(1 for r in fb if r["luna_usage"] and r["luna_usage"][0]["sec"] >= 2.0)
        cnt = {s: collections.Counter() for s in ("now", "new")}
        err = {s: collections.Counter() for s in ("now", "new")}
        cmp_ = collections.Counter()
        for o in out:
            a = key[(o["id"], lang)]
            m = {a: o["A"], ("new" if a == "now" else "now"): o["B"]}
            for s in ("now", "new"):
                cnt[s][m[s]["meaning"]] += 1
                err[s].update(e.get("type") for e in m[s].get("errors", []))
            d = RANK[m["new"]["meaning"]] - RANK[m["now"]["meaning"]]
            kind = rows[(o["id"], lang)]["kind"]
            cmp_[(kind, "나음" if d > 0 else "나쁨" if d < 0 else "같음")] += 1
        md += [f"## {name}", "",
               f"- 문장 {len(mine)}개 중 Luna 번역을 버리고 Translate 로 번역: 2초 넘음 {slow}, 코드 검사에 걸림 {len(fb) - slow}",
               f"- 채점한 문장(두 번역이 다름): {len(out)}", "",
               "| 뜻 (문장 수) | 지금 서비스 | Luna 번역 |", "|---|---|---|"]
        md += [f"| {k} | {cnt['now'][k]} | {cnt['new'][k]} |" for k in RANK]
        md += ["", "| Luna 가 (문장 수) | 말투를 바꾼 문장 | 처음 보는 이름이 든 새 문장 |", "|---|---|---|"]
        md += [f"| 더 {k} | {cmp_[('var', k)]} | {cmp_[('new', k)]} |" for k in ("나음", "나쁨")]
        md += ["", "| 틀린 곳 (곳 수) | 지금 서비스 | Luna 번역 |", "|---|---|---|"]
        md += [f"| {t} | {err['now'][t]} | {err['new'][t]} |" for t in TYPES]
        md.append("")
    (HERE / "results/gen_test_summary.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
