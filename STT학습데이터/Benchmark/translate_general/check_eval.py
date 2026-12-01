"""만든 평가 문장을 코드로 검사한다 (Sonnet이 적은 내용을 그대로 믿지 않음).

  python translate_general/check_eval.py 변형파일.jsonl 새문장파일.jsonl

검사
  공통   : 문장 모양(따옴표·괄호·말줄임표·한자·영어 글자 없음), side 가 위치 나누기(split.json)와 맞는지, 말투 종류가 정해진 것인지
  변형   : 원문의 숫자(연도 등)가 모두 남았는지(실패로 셈), 원문의 용어 가운데 빠진 것(실패 아님, 기록만)
  새 문장 : names 의 이름이 문장에 실제로 있고, 용어표와 300문장 어디에도 없는지(실패로 셈)
"""
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TERMS_CSV = next(p / "gunggeum_stt" for p in Path(__file__).resolve().parents if (p / "gunggeum_stt").is_dir()) / "data" / "translate_terms.csv"
STYLES = {"군말", "더듬기", "어린이", "바꿔말하기", "끊어말하기"}
KINDS = {"임금", "왕비·왕족", "신하·인물", "외국 인물", "사건", "책·문서", "나라·지명", "기관"}
BAD = re.compile(r"[\"'“”‘’()\[\]{}……一-鿿A-Za-z]")
NUM = re.compile(r"\d+(?:\.\d+)?")

src = {r["id"]: r for r in map(json.loads, (HERE / "src300.jsonl").open(encoding="utf-8"))}
split = json.loads((HERE / "split.json").read_text(encoding="utf-8"))
side_of = {l: s for s in ("score", "tune") for l in split[s]}
terms = [r["ko"] for r in csv.DictReader(TERMS_CSV.open(encoding="utf-8")) if " " not in r["ko"]]
all300 = "".join(r["text"] for r in src.values())


def common(r, errs):
    bad = BAD.findall(re.sub(r"(?<=\d)m\b", "", r["text"]))  # 원문에도 있는 길이 단위 '50m' 는 받아쓰기도 그렇게 적음
    if bad:
        errs.append(f"문장 모양: {bad}")
    if side_of.get(r["location"]) != r.get("side"):
        errs.append(f"side 어긋남: {r['location']} → {r.get('side')}")
    if not r.get("style") or set(r["style"]) - STYLES:
        errs.append(f"말투 종류: {r.get('style')}")


def check_variants(path):
    rows = [json.loads(l) for l in Path(path).open(encoding="utf-8") if l.strip()]
    bad, dropped, styles = 0, Counter(), Counter()
    for r in rows:
        errs = []
        common(r, errs)
        s = src.get(r["src_id"])
        if not s:
            errs.append("원문 id 없음")
        else:
            if s["location"] != r["location"]:
                errs.append("원문과 위치가 다름")
            miss = Counter(NUM.findall(s["text"])) - Counter(NUM.findall(r["text"]))
            if miss:
                errs.append(f"숫자 빠짐: {list(miss)}")
            for t in terms:
                if t in s["text"] and t not in r["text"]:
                    dropped[t] += 1
        styles.update(r.get("style") or [])
        if errs:
            bad += 1
            print("✗", r["id"], errs, "|", r["text"])
    print(f"[변형] {len(rows)}줄, 실패 {bad}줄 | 말투 {dict(styles)}")
    print(f"       원문 용어가 바뀐 말로 빠진 곳(실패 아님): {dict(dropped)}")


def check_new(path):
    rows = [json.loads(l) for l in Path(path).open(encoding="utf-8") if l.strip()]
    bad, kinds, styles, verbs = 0, Counter(), Counter(), Counter()
    for r in rows:
        errs = []
        common(r, errs)
        if not r.get("names"):
            errs.append("새 이름 없음")
        for n in r.get("names") or []:
            ko = n["ko"]
            if ko not in r["text"]:
                errs.append(f"문장에 없는 이름: {ko}")
            if ko in all300 or ko in terms:
                errs.append(f"이미 아는 이름: {ko}")
            inner = [t for t in terms if len(t) > 1 and t != ko and t in ko]
            if inner:  # '성삼문' 속 '삼문'처럼 이름 안에 용어 글자가 든 경우 — 실패 아님, 서버가 잘못 감쌀 수 있어 기록
                print("  · 이름 안에 용어 글자:", r["id"], ko, inner)
            if n.get("kind") not in KINDS:
                errs.append(f"종류: {n.get('kind')}")
            kinds[n.get("kind")] += 1
        for v in r.get("verb_terms") or []:
            if v not in terms or not re.search(re.escape(v) + r"(하|했|한|할|함|합|해|되|됐|된|될|됨|됩|돼)", r["text"]):
                errs.append(f"동사 용어 확인 안 됨: {v}")
            verbs[v] += 1
        styles.update(r.get("style") or [])
        if errs:
            bad += 1
            print("✗", r["id"], errs, "|", r["text"])
    particle = sum(1 for r in rows if re.search(r"[가-힣](하고|한테)\s", r["text"]))
    print(f"[새 문장] {len(rows)}줄, 실패 {bad}줄 | 이름 종류 {dict(kinds)} | 동사 용어 {dict(verbs)} | 하고·한테 붙은 줄 약 {particle} | 말투 {dict(styles)}")


if __name__ == "__main__":
    check_variants(sys.argv[1])
    check_new(sys.argv[2])
