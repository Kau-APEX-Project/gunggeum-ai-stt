"""말 끝 → 자막 시간 시험: Luna 받아쓰기 교정과 Luna 번역(영어·태국어)을 빠른 처리(service_tier="fast")로 동시에 부른다.

  python translate_general/e2e_fast.py [--limit N] [--cap 0.15] [--chars 12000]
  python translate_general/e2e_fast.py --report      저장된 결과로 요약만 (과금 없음)

한 문장(조용한 녹음 180문장의 서버 교정 단계 문장, 11/22 결과)마다 세 호출을 동시에 시작:
  교정      gunggeum-ai-stt/gunggeum_stt/luna_correct.py 와 같은 지시문·답 모양·설정 + service_tier="fast"
  번역 en/th  fast_test.py 와 같은 방식 (서버 코드 AwsTranslator 가 용어를 감싸고 Luna 가 번역)
교정문이 넣은 문장과 같으면 Luna 번역을 자막으로 쓰고, 다르면 Luna 번역을 버리고 교정문을 Amazon Translate
(서버 코드 AwsTranslator + boto3, 지금 서비스 방식)로 영어·태국어 동시에 번역한다.
  문장 전체 시간(total_sec): 안 바뀜 = 세 호출 중 가장 늦은 것 / 바뀜 = 교정 + Translate 두 언어 중 늦은 것
문장은 한 번에 하나씩 차례로. 결과: translate_general/results/e2e_fast_quiet.jsonl — 문장마다 바로 저장, 다시 돌리면 이어 하기.
키: OpenAI 는 ~/.config/gungeum/openai.env 를 읽기만 함(안기겸 OpenAI 키), AWS 는 AWS_PROFILE=gungeum-team 의 Translate(서울)만.
상한(--cap 달러, --chars Translate 글자)은 저장된 결과까지 합친 값으로 본다.
"""
import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
for _k in ("TRANSLATE_TERM_MODE", "TRANSLATE_TERMS_PATH", "TRANSLATE_TERMINOLOGY"):
    os.environ.pop(_k, None)
os.environ["TRANSLATE_PROVIDER"] = "aws"
import luna_translate_eval as L  # noqa: E402
import notice_translate_eval as N  # noqa: E402
import fast_test as F  # noqa: E402  (call·Client — 빠른 처리 Luna 번역)

STT = next(p / "gunggeum_stt" for p in Path(__file__).resolve().parents if (p / "gunggeum_stt").is_dir())  # 저장소의 gunggeum_stt
OUT = HERE / "results" / "e2e_fast_quiet.jsonl"
PRICE = (0.20, 1.00)  # 빠른 처리, 달러 / 100만 토큰 (입력, 출력)
TRANSLATE_PRICE = 15.0  # 달러 / 100만 글자
OTHER = re.compile(r"[Ѐ-ӿ぀-ヿ一-鿿؀-ۿऀ-ॿ"
                   r"ăâđêôơưĂÂĐÊÔƠƯẠ-ỹ]")  # 키릴·일본어·한자·아랍·데바나가리·베트남어 글자
THAI = re.compile(r"[฀-๿]")


def luna_correct_src():
    """luna_correct.py 의 SYSTEM·SCHEMA·MODEL 을 그대로 읽음 (패키지 전체를 불러오지 않게 파일만)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("luna_correct_src", STT / "luna_correct.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


C = luna_correct_src()


def correct(text, terms):
    """교정 한 번 → (교정문, 초, 응답 service_tier, usage, 받은 글 그대로). 답이 비거나 모양이 틀리면 넣은 문장(서버와 같음)"""
    body = {"model": C.MODEL, "reasoning": {"effort": "none"}, "max_output_tokens": 256, "instructions": C.SYSTEM,
            "input": f"용어 목록: {', '.join(terms)}\n문장: {text}",
            "text": {"format": {"type": "json_schema", "name": "out", "schema": C.SCHEMA, "strict": True}},
            "service_tier": "fast"}
    req = urllib.request.Request("https://api.openai.com/v1/responses", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {F.key()}"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenAI 오류 {e.code}: {e.read()[:300]!r}")
    sec = time.perf_counter() - t
    raw = "".join(c["text"] for o in res["output"] if o["type"] == "message" for c in o["content"] if c["type"] == "output_text")
    try:
        fixed, bad = json.JSONDecoder().raw_decode(raw.strip())[0]["corrected"].strip(), False
    except Exception:
        fixed, bad = "", True
    return fixed or text, sec, res.get("service_tier"), res["usage"], raw, bad or not fixed


class Counting:
    """boto3 translate 를 감싸 보낸 글자를 세고, 상한을 넘게 될 요청은 보내지 않음"""

    def __init__(self, real, used, cap):
        self.real, self.used, self.cap, self.lock = real, used, cap, threading.Lock()

    def translate_text(self, **kw):
        with self.lock:
            if self.used + len(kw["Text"]) > self.cap:
                raise RuntimeError(f"Translate 글자 상한 {self.cap}자를 넘게 되어 멈춤 (지금까지 {self.used}자)")
            self.used += len(kw["Text"])
        return self.real.translate_text(**kw)


class Timed:
    """한 번의 AwsTranslator.translate 안에서 Translate 를 부른 기록 (연도를 지어내면 한 번 더 부름)"""

    def __init__(self, inner):
        self.inner, self.calls = inner, []

    def translate_text(self, **kw):
        t = time.perf_counter()
        res = self.inner.translate_text(**kw)
        self.calls.append({"sent": kw["Text"], "chars": len(kw["Text"]), "sec": round(time.perf_counter() - t, 3)})
        return res


def luna_translate(mod, text, lang):
    c = F.Client("fast")
    t = time.perf_counter()
    out = asyncio.run(mod.AwsTranslator(c).translate(text, lang))
    return out, time.perf_counter() - t, c.calls


def aws_translate(mod, counting, text, lang):
    c = Timed(counting)
    t = time.perf_counter()
    out = asyncio.run(mod.AwsTranslator(c).translate(text, lang))
    return out, time.perf_counter() - t, c.calls


def load_rows():
    return [json.loads(l) for l in OUT.open(encoding="utf-8")] if OUT.exists() else []


def openai_cost(rows):
    tin = sum(r["correct"]["in"] + sum(c["in"] for g in ("en", "th") for c in r["luna"][g]["calls"]) for r in rows)
    tout = sum(r["correct"]["out"] + sum(c["out"] for g in ("en", "th") for c in r["luna"][g]["calls"]) for r in rows)
    return tin, tout, (tin * PRICE[0] + tout * PRICE[1]) / 1e6


def translate_chars(rows):
    return sum(c["chars"] for r in rows if r["changed"] for g in ("en", "th") for c in r["aws"][g]["calls"])


def run(a):
    mod = N.load(HERE / "be_api")
    mod.glossary()
    hints = json.loads((STT / "data" / "hints_by_location.json").read_text(encoding="utf-8"))
    rows = load_rows()
    done = {r["id"] for r in rows}
    todo = [x for x in L.inputs("quiet", "B") if x[1] not in done]
    if a.limit:
        todo = todo[:a.limit]
    _, _, spent = openai_cost(rows)
    counting = None  # 처음 바뀐 문장이 나올 때 만듦
    used = translate_chars(rows)
    with OUT.open("a", encoding="utf-8") as fp, ThreadPoolExecutor(5) as ex:
        for n, (_cond, uid, text, loc, ref) in enumerate(todo, 1):
            if spent > a.cap:
                raise SystemExit(f"OpenAI 비용 상한 {a.cap}달러를 넘어 멈춤 ({spent:.4f}달러)")
            text = text.strip()
            t0 = time.perf_counter()
            fc = ex.submit(correct, text, hints[loc])
            fl = {g: ex.submit(luna_translate, mod, text, g) for g in ("en", "th")}
            fixed, csec, ctier, cusage, craw, cbad = fc.result()
            changed = fixed != text
            aws = None
            if changed:
                if counting is None:
                    import boto3
                    print("AWS 계정", boto3.client("sts").get_caller_identity()["Account"], flush=True)
                    counting = Counting(boto3.client("translate", region_name="ap-northeast-2"), used, a.chars)
                fa = {g: ex.submit(aws_translate, mod, counting, fixed, g) for g in ("en", "th")}
                aws = {g: fa[g].result() for g in ("en", "th")}  # 상한에 걸리면 여기서 멈추고 이 문장은 저장하지 않음
            luna = {g: fl[g].result() for g in ("en", "th")}
            wall = time.perf_counter() - t0
            total = csec + max(aws[g][1] for g in aws) if changed else max(csec, *(luna[g][1] for g in luna))
            row = {"id": uid, "location": loc, "ref": ref, "input": text, "corrected": fixed, "changed": changed,
                   "correct": {"sec": round(csec, 3), "tier_got": ctier, "in": cusage["input_tokens"], "out": cusage["output_tokens"],
                               "raw": craw, "fallback": cbad},
                   "luna": {g: {"out": luna[g][0], "sec": round(luna[g][1], 3), "calls": luna[g][2]} for g in luna},
                   "aws": {g: {"out": aws[g][0], "sec": round(aws[g][1], 3), "calls": aws[g][2]} for g in aws} if changed else None,
                   "final": {g: (aws[g][0] if changed else luna[g][0]) for g in ("en", "th")},
                   "final_by": "Amazon Translate" if changed else "Luna",
                   "total_sec": round(total, 3), "wall_sec": round(wall, 3)}
            fp.write(json.dumps(row, ensure_ascii=False) + "\n")
            fp.flush()
            rows.append(row)
            _, _, spent = openai_cost(rows)
            if n % 20 == 0:
                print(f"{n}/{len(todo)} | OpenAI {spent:.4f}달러, Translate {counting.used if counting else used}자", flush=True)
    print(f"끝 {len(todo)}문장 | 합계 {len(rows)}문장, OpenAI {spent:.4f}달러, Translate {translate_chars(rows)}자", flush=True)


def stat(xs):
    xs = sorted(xs)
    return {"n": len(xs), "평균": round(statistics.mean(xs), 2), "가운데값": round(statistics.median(xs), 2),
            "열에 아홉": round(xs[int(0.9 * (len(xs) - 1))], 2), "최대": round(xs[-1], 2)}


def report():
    rows = load_rows()
    ch = [r for r in rows if r["changed"]]
    print("문장", len(rows), "| 교정이 바꾼 문장", len(ch), "| 답 모양이 틀려 넣은 문장을 쓴 것", sum(r["correct"]["fallback"] for r in rows))
    print("글자 오류율(%) 넣은 문장", L.cer(rows, "input"), "/ 빠른 처리 교정문", L.cer(rows, "corrected"))
    d = {(r["cond"], r["id"]): r["D"] for r in map(json.loads, (HERE.parent / "results_slm" / "gpt-6-luna+json_raw.jsonl").open(encoding="utf-8"))}
    print("  같은 문장들의 11/22 일반 처리 교정문", L.cer([{**r, "D": d[("quiet", r["id"])]} for r in rows], "D"),
          "| 11/22 교정문과 다른 문장", sum(d[("quiet", r["id"])].strip() != r["corrected"] for r in rows))
    print("시간(초)")
    print("  교정 호출", stat([r["correct"]["sec"] for r in rows]))
    for g in ("en", "th"):
        print(f"  Luna 번역 {g}", stat([r["luna"][g]["sec"] for r in rows]))
    print("  Luna 번역 두 언어 중 늦은 것", stat([max(r["luna"][g]["sec"] for g in ("en", "th")) for r in rows]))
    if ch:
        for g in ("en", "th"):
            print(f"  Amazon Translate {g} (바뀐 문장)", stat([r["aws"][g]["sec"] for r in ch]))
        print("  문장 전체 — 바뀐 문장", stat([r["total_sec"] for r in ch]))
    print("  문장 전체 — 안 바뀐 문장", stat([r["total_sec"] for r in rows if not r["changed"]]))
    tot = stat([r["total_sec"] for r in rows])
    print("  문장 전체", tot, "| 받아쓰기 0.8초 더한 열에 아홉", round(tot["열에 아홉"] + 0.8, 2),
          "| 0.8초 더해 3초 넘는 문장", sum(r["total_sec"] + 0.8 > 3 for r in rows))
    print("  교정이 3초(서버 제한)를 넘긴 문장", sum(r["correct"]["sec"] > 3 for r in rows))
    tiers = [r["correct"]["tier_got"] for r in rows] + [c["tier_got"] for r in rows for g in ("en", "th") for c in r["luna"][g]["calls"]]
    print("OpenAI 호출", len(tiers), "| service_tier 가 fast 가 아닌 것", sum(t != "fast" for t in tiers), {t: tiers.count(t) for t in set(tiers)})
    print("Luna 번역을 두 번 부른 것(연도)", sum(len(r["luna"][g]["calls"]) > 1 for r in rows for g in ("en", "th")),
          "| Translate 를 두 번 부른 것", sum(len(r["aws"][g]["calls"]) > 1 for r in ch for g in ("en", "th")))
    for g in ("en", "th"):
        outs = [(r["id"], r["final_by"], r["final"][g]) for r in rows]
        han = [o for o in outs if L.HANGUL.search(o[2])]
        oth = [o for o in outs if OTHER.search(o[2]) or (g == "en" and THAI.search(o[2]))]
        mk = [o for o in outs if N.MARKUP.search(o[2])]
        print(f"최종 자막 {g}: 한글이 남은 문장 {len(han)}, 다른 문자가 섞인 문장 {len(oth)}, 표시가 남은 문장 {len(mk)}")
        for o in han + oth + mk:
            print("   ", o)
    tin, tout, usd = openai_cost(rows)
    chars = translate_chars(rows)
    print(f"비용: OpenAI 입력 {tin} 출력 {tout} 토큰 = {usd:.4f}달러 | Translate {chars}자 = {chars * TRANSLATE_PRICE / 1e6:.4f}달러")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--cap", type=float, default=0.15)
    ap.add_argument("--chars", type=int, default=12000)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    report() if a.report else run(a)


if __name__ == "__main__":
    main()
