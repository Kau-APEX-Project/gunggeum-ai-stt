"""용어 감싸기 개선 첫 시험: 용어를 로마자 토막으로 바꾸지 않고 한국어 그대로 번호 표시만 붙여 Translate에 보낸다.
  지금 서비스:  <span translate="no">Geunjeongjeon</span>은 …
  이번 시험:    <i id="1">근정전</i>은 …   → 번역 뒤 id 자리를 그 언어 카드 표기로 덮어씀

볼 것 (채점 없음)
  ① 표시와 번호가 번역 뒤에도 하나씩 그대로 남는가
  ② 표시를 뗀 번역문이 'Translate 그대로'(기준선 baseline300.jsonl 의 plain) 결과와 같은가
  ③ 표시가 빠지거나 겹친 문장의 비율

  python translate_general/ntag_test.py [--dry] [--cap 10000]
결과: translate_general/results/ntag_test.jsonl (한 건마다 바로 저장, 다시 돌리면 이어 하기)
계정: AWS_PROFILE=gungeum-team 의 Amazon Translate(서울)만.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import notice_translate_eval as N  # noqa: E402

OUT = HERE / "results" / "ntag_test.jsonl"
MUST = ["U128", "U293", "U298", "U276"]  # 자경전·신정왕후 / 왕비·세자빈 산실 / 일제강점기 / 어진 성품
TAG = re.compile(r'<i id="?(\d+)"?>(.*?)</i>', re.S)


def tagged(mod, table, text, lang):
    """용어마다 <i id="n">한국어</i>. 동사로 쓰인 용어도 지금 서비스처럼 감쌈(감싸는 범위는 그대로, 방식만 바꿈)"""
    terms = mod.term_table(lang, table)
    out, labels, n = [], {}, 0
    for head, term, rest in mod._each_term(text, terms):
        if term:
            n += 1
            labels[str(n)] = table[term][lang]
            out.append(f'{head}<i id="{n}">{term}</i>{rest}')
        else:
            out.append(head + rest)
    return "".join(out), labels


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--cap", type=int, default=10000)
    a = ap.parse_args()
    mod = N.load(HERE / "be_api")
    table = mod.glossary()
    src = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "src300.jsonl").open(encoding="utf-8")}
    plain = {}
    for l in (HERE / "results" / "baseline300.jsonl").open(encoding="utf-8"):
        r = json.loads(l)
        if r["way"] == "plain":
            plain[(r["id"], r["lang"])] = r["out"]
    # 다듬기용(tune) 문장만. 꼭 넣을 4문장 + 용어가 많은 문장 순
    tune = [r for r in src.values() if r["side"] == "tune"]
    count = {r["id"]: tagged(mod, table, r["text"], "en")[0].count("<i ") for r in tune}
    pick = [i for i in MUST if i in count]
    pick += [r["id"] for r in sorted(tune, key=lambda r: -count[r["id"]]) if r["id"] not in pick][:30 - len(pick)]
    print("빠진 꼭 넣을 문장(채점용이라 뺌):", [i for i in MUST if i not in count], flush=True)

    jobs = []
    for i in pick:
        for lang in ("en", "th"):
            text, labels = tagged(mod, table, src[i]["text"], lang)
            jobs.append((i, lang, text, labels))
    chars = sum(len(t) for _i, _l, t, _lab in jobs)
    print(f"문장 {len(pick)}개 × 2언어 = {len(jobs)}건, 보낼 글자 {chars}자 (약 {chars * 15 / 1e6:.3f}달러)", flush=True)
    if a.dry:
        for j in jobs[:4]:
            print(j[0], j[1], j[2])
        return
    if chars > a.cap:
        raise SystemExit(f"글자 상한 {a.cap}자를 넘음")
    import boto3
    print("AWS 계정", boto3.client("sts").get_caller_identity()["Account"], flush=True)
    tr = boto3.client("translate", region_name="ap-northeast-2")
    done = set()
    if OUT.exists():
        done = {(json.loads(l)["id"], json.loads(l)["lang"]) for l in OUT.open(encoding="utf-8")}
    with OUT.open("a", encoding="utf-8") as f:
        for i, lang, text, labels in jobs:
            if (i, lang) in done:
                continue
            out = tr.translate_text(Text=text, SourceLanguageCode="ko", TargetLanguageCode=lang)["TranslatedText"]
            found = TAG.findall(out)
            ids = [k for k, _ in found]
            stripped = TAG.sub(lambda m: m.group(2), out)
            final = TAG.sub(lambda m: labels.get(m.group(1), m.group(2)), out)
            rec = {"id": i, "lang": lang, "sent": text, "out": out, "labels": labels,
                   "ids_sent": sorted(labels, key=int), "ids_got": ids,
                   "all_kept_once": sorted(ids, key=int) == sorted(labels, key=int),
                   "stripped": stripped, "plain": plain.get((i, lang)), "same_as_plain": stripped.strip() == (plain.get((i, lang)) or "").strip(),
                   "final": final}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    print("끝", flush=True)


if __name__ == "__main__":
    main()
