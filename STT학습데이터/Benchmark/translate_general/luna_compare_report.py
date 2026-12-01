"""지금 서비스(Translate) 대 번역기만 Luna(11/27 '서버 용어 고정 + Luna 번역') 비교 집계. 과금 없음.
  A = 지금 서비스 (baseline300.jsonl 의 server, 12/1 develop 코드)
  B = Luna 번역 (results_luna_translate/ref300_{en,th}_wrap_raw.jsonl, 11/27, 그때 용어표)
  채점: judge_luna/out_*.jsonl (기준선과 같은 RUBRIC, A·B 를 한 번에 나란히 매김)

  python translate_general/luna_compare_report.py → 출력 + results/luna_compare_summary.md
"""
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]{2,}")
OTHER = re.compile(r"[Ѐ-ӿĀ-ɏḀ-ỿ一-鿿]")  # 키릴·베트남어 등 확장 라틴·한자
RANK = {"맞음": 2, "조금 어긋남": 1, "틀림": 0}


def main():
    out = []
    say = out.append
    for lang in ("en", "th"):
        js = []
        for p in "ab":
            f = HERE / "judge_luna" / f"out_{lang}_{p}.jsonl"
            if f.exists():
                js += [json.loads(l) for l in f.open(encoding="utf-8") if l.strip()]
        inp = {}
        for p in "ab":
            for l in (HERE / "judge_luna" / f"in_{lang}_{p}.jsonl").open(encoding="utf-8"):
                x = json.loads(l)
                inp[x["id"]] = x
        say(f"\n## {'영어' if lang == 'en' else '태국어'} (채점 {len(js)}문장)\n")
        say("| 코드로 센 지표 (문장 수) | 지금 서비스 | Luna 번역 |\n|---|---|---|")
        for name, rx in (("한글이 남음 (↓)", HANGUL), ("다른 문자(키릴·베트남어 등)가 섞임 (↓)", OTHER)):
            say(f"| {name} | {sum(bool(rx.search(x['A'])) for x in inp.values())} | {sum(bool(rx.search(x['B'])) for x in inp.values())} |")
        if lang == "th":
            say(f"| 영어 낱말이 남음 (↓) | {sum(bool(LATIN.search(x['A'])) for x in inp.values())} | {sum(bool(LATIN.search(x['B'])) for x in inp.values())} |")
        if not js:
            continue
        say("\n| 뜻 (문장 수) | 지금 서비스 | Luna 번역 |\n|---|---|---|")
        for v in ("맞음", "조금 어긋남", "틀림"):
            say(f"| {v} | {sum(j['A']['meaning'] == v for j in js)} | {sum(j['B']['meaning'] == v for j in js)} |")
        say(f"| 판단이 확실하지 않음 | {sum(not j['A'].get('sure', True) for j in js)} | {sum(not j['B'].get('sure', True) for j in js)} |")
        better = [j['id'] for j in js if RANK[j['B']['meaning']] > RANK[j['A']['meaning']]]
        worse = [j['id'] for j in js if RANK[j['B']['meaning']] < RANK[j['A']['meaning']]]
        say("\n| 문장별 비교 | 문장 수 |\n|---|---|")
        say(f"| Luna가 더 나음 | {len(better)} |")
        say(f"| Luna가 더 나쁨 | {len(worse)} |")
        say(f"| 같음 | {len(js) - len(better) - len(worse)} |")
        for w, name in (("A", "지금 서비스"), ("B", "Luna 번역")):
            c = Counter(e.get("type", "기타") for j in js for e in j[w].get("errors", []))
            say(f"\n{name} 틀린 곳 종류: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
        say(f"\nLuna가 더 나쁜 문장 id: {', '.join(worse)}")
    text = "\n".join(out)
    print(text)
    (HERE / "results" / "luna_compare_summary.md").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
