"""기준선 집계: baseline300.jsonl(번역) + judge/out_*.jsonl(Sonnet 채점)을 합쳐 표로 낸다. 과금 없음.
  A = Translate 그대로(plain), B = 지금 서비스(server, develop 서버 코드)

  python translate_general/baseline_report.py  →  표를 출력하고 results/baseline300_summary.md 로 저장
코드로 세는 것: 한글 남은 문장, 태국어에 라틴 글자 남은 문장, 감싼 표시 남은 문장, 연도 보존, 용어 표기 일치(지금 서비스만 의미 있음)
채점으로 세는 것: 뜻(맞음·조금 어긋남·틀림), 틀린 곳 종류, A·B가 엇갈린 문장(원인 가르기)
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import notice_translate_eval as N  # noqa: E402

mod = N.load(HERE / "be_api")
TABLE = mod.glossary()
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]{2,}")
YEAR = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")
WAY = {"plain": "A", "server": "B"}
NAME = {"A": "Translate 그대로", "B": "지금 서비스"}


def noun_labels(text, lang):
    terms = mod.term_table(lang, TABLE)
    return [TABLE[t][lang] for _h, t, rest in mod._each_term(text, terms) if t and not mod.VERB.match(rest)]


def main():
    rows = [json.loads(l) for l in (HERE / "results" / "baseline300.jsonl").open(encoding="utf-8")]
    judge = {}
    for p in sorted((HERE / "judge").glob("out_*.jsonl")):
        for l in p.open(encoding="utf-8"):
            if l.strip():
                j = json.loads(l)
                judge[(j["id"], j["lang"])] = j
    out = []
    say = out.append
    for lang in ("en", "th"):
        say(f"\n## {'영어' if lang == 'en' else '태국어'}\n")
        code = defaultdict(lambda: [0, 0])
        for r in rows:
            if r["lang"] != lang:
                continue
            w = WAY[r["way"]]
            o = r["out"]
            code[(w, "한글 남은 문장 (개, ↓)")][0] += bool(HANGUL.search(o))
            if lang == "th":
                code[(w, "라틴 글자 남은 문장 (개, ↓)")][0] += bool(LATIN.search(o))
            code[(w, "감싼 표시 남은 문장 (개, ↓)")][0] += ("translate=" in o or "GGT" in o)
            ys = YEAR.findall(r["src"])
            code[(w, "연도 보존 (개, ↑)")][0] += sum(1 for y in ys if y in o)
            code[(w, "연도 보존 (개, ↑)")][1] += len(ys)
            labs = noun_labels(r["src"], lang)
            code[(w, "용어 표기 일치 (개, ↑)")][0] += sum(1 for x in labs if x.lower() in o.lower())
            code[(w, "용어 표기 일치 (개, ↑)")][1] += len(labs)
        say("| 코드로 센 지표 | Translate 그대로 | 지금 서비스 |\n|---|---|---|")
        for m in dict.fromkeys(k[1] for k in code):
            cells = []
            for w in "AB":
                v = code[(w, m)]
                cells.append(f"{v[0]}/{v[1]}" if v[1] else f"{v[0]}/300")
            say(f"| {m} | {cells[0]} | {cells[1]} |")
        js = [judge[k] for k in judge if k[1] == lang]
        if not js:
            say("\n(채점 결과 없음)")
            continue
        say(f"\n채점한 문장 {len(js)}개\n")
        say("| 뜻 (Sonnet 채점) | Translate 그대로 | 지금 서비스 |\n|---|---|---|")
        for v in ("맞음", "조금 어긋남", "틀림"):
            say(f"| {v} (개) | {sum(j['A']['meaning'] == v for j in js)} | {sum(j['B']['meaning'] == v for j in js)} |")
        say(f"| 판단이 확실하지 않음 (개) | {sum(not j['A'].get('sure', True) for j in js)} | {sum(not j['B'].get('sure', True) for j in js)} |")
        rank = {"맞음": 2, "조금 어긋남": 1, "틀림": 0}
        a_better = [j["id"] for j in js if rank[j["A"]["meaning"]] > rank[j["B"]["meaning"]]]
        b_better = [j["id"] for j in js if rank[j["B"]["meaning"]] > rank[j["A"]["meaning"]]]
        both_bad = [j["id"] for j in js if j["A"]["meaning"] == "틀림" and j["B"]["meaning"] == "틀림"]
        say("\n| 원인 가르기 | 문장 (개) |\n|---|---|")
        say(f"| 지금 서비스가 Translate 그대로보다 나쁨 (우리 코드 탓) | {len(a_better)} |")
        say(f"| 지금 서비스가 더 나음 (우리 코드 덕) | {len(b_better)} |")
        say(f"| 둘 다 틀림 (Translate 한계) | {len(both_bad)} |")
        for w in "AB":
            c = Counter(e.get("type", "기타") for j in js for e in j[w].get("errors", []))
            say(f"\n{NAME[w]} 틀린 곳 종류: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
        say(f"\n우리 코드 탓 문장 id: {', '.join(a_better)}")
    text = "\n".join(out)
    print(text)
    (HERE / "results" / "baseline300_summary.md").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
