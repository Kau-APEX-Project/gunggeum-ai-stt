"""ctx_eval.py 결과를 정답 번역 없이 채점한다 (과금 없음).

  python translate_general/score_ctx.py results/ctx_tune.jsonl

지금 서버(now) / 새 방식(ctx) 을 언어별로 나란히:
  한글이 남은 문장, 태국어에 표시 밖 라틴 글자가 남은 문장(새 이름 표시는 뺌), 번역 제외 표시가 남은 문장
  용어 표기 일치: 원문에서 이름(명사)으로 쓰인 용어의 그 언어 표기가 번역문에 있는가 (동사로 쓰인 용어는 셈에서 뺌)
  연도 보존: 원문의 네 자리 연도가 번역문에 모두 있는가
  새 이름 보존(새 문장만): names 의 이름을 Luna 가 표시했는가, 그 로마자가 번역문에 남았는가
  말투가 달라도 같은 번역인가(변형만): 원문 번역과 변형 번역에 나온 용어 표기·연도가 같은가
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import notice_translate_eval as N  # noqa: E402

mod = N.load(HERE / "be_api")
TABLE = mod.glossary()
VERB = mod.VERB
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]{2,}")
YEAR = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")


def noun_terms(text, lang):
    """원문에서 이름(명사)으로 쓰인 용어 → 그 언어 표기 (서버의 용어 찾기 규칙 그대로)"""
    terms = mod.term_table(lang, TABLE)
    return [TABLE[t][lang] for _h, t, rest in mod._each_term(text, terms) if t and not VERB.match(rest)]


def found(labels, out):
    low = out.lower()
    return sum(1 for x in labels if x.lower() in low), len(labels)


def main(path):
    rows = [json.loads(l) for l in Path(path).open(encoding="utf-8")]
    new_names = {}
    for name in ("pilot_new", "batch_new_tune", "batch_new_score"):
        p = HERE / f"{name}.jsonl"
        if p.exists():
            for l in p.open(encoding="utf-8"):
                r = json.loads(l)
                new_names[r["id"]] = [n["ko"] for n in r["names"]]
    by_id = {r["id"]: r for r in rows}
    table = defaultdict(lambda: defaultdict(lambda: [0, 0]))  # [묶음][지표] = [맞음, 전체]
    for r in rows:
        for lang in ("en", "th"):
            for way in ("now", "ctx"):
                out = r[f"{way}_{lang}"]
                key = (r["kind"], lang, way)
                t = table[key]
                t["한글 남음(문장)"][0] += bool(HANGUL.search(out)); t["한글 남음(문장)"][1] += 1
                t["표시 남음(문장)"][0] += ("translate=" in out or "GGT" in out); t["표시 남음(문장)"][1] += 1
                if lang == "th":
                    marks = [m[1] for m in r["marks"]] if way == "ctx" else []
                    rest = out
                    for m in marks:
                        rest = rest.replace(m.strip(), "")
                    t["라틴 남음(태국어,문장)"][0] += bool(LATIN.search(rest)); t["라틴 남음(태국어,문장)"][1] += 1
                ok, n = found(noun_terms(r["text"], lang), out)
                t["용어 표기 일치"][0] += ok; t["용어 표기 일치"][1] += n
                ys = YEAR.findall(r["text"])
                t["연도 보존"][0] += sum(1 for y in ys if y in out); t["연도 보존"][1] += len(ys)
                if r["kind"] == "new" and way == "ctx":
                    names = new_names.get(r["id"], [])
                    marked = {m[0].strip() for m in r["marks"]}
                    t["새 이름 표시됨"][0] += sum(1 for n in names if any(n in m for m in marked)); t["새 이름 표시됨"][1] += len(names)
                    t["표시 로마자 남음"][0] += sum(1 for m in r["marks"] if m[1].strip().lower() in out.lower()); t["표시 로마자 남음"][1] += len(r["marks"])
                if r["kind"] == "var" and r["src_id"] in by_id:
                    o = by_id[r["src_id"]][f"{way}_{lang}"]
                    labels = noun_terms(by_id[r["src_id"]]["text"], lang)
                    same = [x for x in labels if (x.lower() in o.lower()) == (x.lower() in out.lower())]
                    t["원문 번역과 용어 같음"][0] += len(same); t["원문 번역과 용어 같음"][1] += len(labels)
    metrics = ["한글 남음(문장)", "라틴 남음(태국어,문장)", "표시 남음(문장)", "용어 표기 일치", "연도 보존", "원문 번역과 용어 같음", "새 이름 표시됨", "표시 로마자 남음"]
    for kind in ("orig", "var", "new"):
        for lang in ("en", "th"):
            print(f"\n[{ {'orig': '원문', 'var': '말투 변형', 'new': '새 이름 문장'}[kind]} · {lang}]")
            print("| 지표 | 지금 서버 | 새 방식 |\n|---|---|---|")
            for m in metrics:
                cells = []
                for way in ("now", "ctx"):
                    v = table[(kind, lang, way)].get(m)
                    cells.append(f"{v[0]}/{v[1]}" if v and v[1] else "")
                if any(cells):
                    print(f"| {m} | {cells[0]} | {cells[1]} |")
    secs = sorted(r["luna_sec"] for r in rows if r["luna_sec"])
    if secs:
        print(f"\nLuna 한 번 걸린 시간: 평균 {sum(secs) / len(secs):.2f}초, p90 {secs[int(len(secs) * 0.9)]:.2f}초 ({len(secs)}번)")


if __name__ == "__main__":
    main(sys.argv[1])
