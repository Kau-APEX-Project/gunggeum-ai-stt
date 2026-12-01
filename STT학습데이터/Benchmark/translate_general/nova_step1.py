"""1단계 시험: 서버 번역 코드(be_api 사본, AwsTranslator)의 번역기 자리에 Bedrock Nova Micro 를 끼워 문장 7개를 영어·태국어로 옮긴다.

서버 코드가 용어·연도를 번역 제외 표시로 감싸 보내고, Nova 답을 받아 표시를 그 언어 표기로 되돌린다(실제 방식 그대로).
Nova 에 주는 맥락(문장마다): 위치, 그 위치 용어와 뜻, 같은 위치의 앞 문장 2개.

  AWS_PROFILE=gungeum-team python -I translate_general/nova_step1.py [--dry]
    --dry  Nova 를 부르지 않고 보낼 글만 찍음 (과금 없음)
결과: translate_general/results/nova_step1.jsonl (한 건 받을 때마다 덧붙임, 이미 있는 id·언어는 건너뜀)
상한: 호출 30번, 0.05달러. 넘으면 바로 멈춤.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(HERE))
os.environ["TRANSLATE_PROVIDER"] = "aws"
for _k in ("TRANSLATE_TERM_MODE", "TRANSLATE_TERMS_PATH", "TRANSLATE_TERMINOLOGY"):
    os.environ.pop(_k, None)
import ctx_eval as C  # noqa: E402  (term_list·previous 만 씀. Luna·Translate 는 부르지 않음)
import notice_translate_eval as N  # noqa: E402

OUT = HERE / "results" / "nova_step1.jsonl"
IDS = ["U001", "U134", "U174", "U188", "U226", "U253", "U287"]
MODEL = "apac.amazon.nova-micro-v1:0"
REGION = "ap-northeast-2"
PRICE = (0.041, 0.164)  # 달러 / 100만 토큰 (입력, 출력)
MAX_CALLS, CAP = 30, 0.05
LANG = {"en": "영어", "th": "태국어"}
OLD = {"en": BENCH / "results_translate" / "server300_raw_en_pr19.jsonl",
       "th": BENCH / "results_translate" / "server300_raw_th_pr20.jsonl"}

SYSTEM = ("너는 조선 궁궐(경복궁) 해설 자막 번역기다. 해설사가 관람객에게 한 한국어 문장을 {lang}로 자연스럽게 번역한다.\n"
          "1) <span translate=\"no\">…</span> 으로 감싼 부분은 표시와 안의 글자를 바꾸지 않고 번역문의 알맞은 자리에 그대로 둔다.\n"
          "2) 문장에 없는 내용을 덧붙이거나 빼지 않는다.\n"
          "3) 번역문에 한국어를 남기지 않는다.\n"
          "4) 한국 사람과 임금의 이름은 국어의 로마자 표기법에 따라 적는다. 중국식 읽기로 적지 않는다.\n"
          "5) 위치, 용어 목록, 앞 문장은 낱말의 뜻과 누구를 말하는지 판단하는 데만 쓰고 번역문에 옮기지 않는다.\n"
          "6) 번역문만 출력한다.")


class NovaClient:
    """서버 AwsTranslator 가 부르는 translate_text 자리에 Nova Micro(Converse)를 끼움. 맥락은 문장마다 바깥에서 넣어 둠"""

    def __init__(self, real):
        self.real = real
        self.calls = 0
        self.tok = [0, 0]
        self.context = ""
        self.log = []

    def cost(self):
        return (self.tok[0] * PRICE[0] + self.tok[1] * PRICE[1]) / 1e6

    def translate_text(self, Text, SourceLanguageCode, TargetLanguageCode, **_kw):
        system = SYSTEM.format(lang=LANG[TargetLanguageCode])
        user = f"{self.context}\n\n번역할 문장: {Text}"
        if self.real is None:
            self.log.append({"sent": Text, "system": system, "user": user})
            return {"TranslatedText": Text}
        for attempt in range(3):
            if self.calls >= MAX_CALLS:
                raise SystemExit(f"호출 상한 {MAX_CALLS}번에 닿아 멈춤")
            self.calls += 1
            t = time.perf_counter()
            try:
                res = self.real.converse(modelId=MODEL, system=[{"text": system}],
                                         messages=[{"role": "user", "content": [{"text": user}]}],
                                         inferenceConfig={"temperature": 0, "maxTokens": 400})
                break
            except Exception as e:  # 실패도 한 번으로 셈
                print(f"  호출 실패({attempt + 1}번째): {type(e).__name__}: {str(e)[:200]}", flush=True)
                if attempt == 2:
                    raise SystemExit("세 번 실패해 멈춤")
                time.sleep(2 ** attempt)
        sec = time.perf_counter() - t
        raw = "".join(c.get("text", "") for c in res["output"]["message"]["content"])
        u = res["usage"]
        self.tok[0] += u["inputTokens"]
        self.tok[1] += u["outputTokens"]
        self.log.append({"sent": Text, "raw": raw, "sec": round(sec, 3), "latencyMs": res["metrics"]["latencyMs"],
                         "in": u["inputTokens"], "out": u["outputTokens"], "stop": res.get("stopReason")})
        if self.cost() > CAP:
            raise SystemExit(f"비용 상한 {CAP}달러를 넘어 멈춤 ({self.cost():.5f}달러)")
        return {"TranslatedText": raw.strip()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    mod = N.load(HERE / "be_api")
    table = mod.glossary()
    src = C.read_jsonl(HERE / "src300.jsonl")
    by_id = {r["id"]: r for r in src}
    old = {lang: {r["id"]: r for r in C.read_jsonl(p)} for lang, p in OLD.items()}
    real = None
    if not a.dry:
        if os.environ.get("AWS_PROFILE") != "gungeum-team":
            raise SystemExit("AWS_PROFILE=gungeum-team 으로만 돌림")
        import boto3
        from botocore.config import Config
        real = boto3.client("bedrock-runtime", region_name=REGION,
                            config=Config(retries={"total_max_attempts": 1}, read_timeout=30, connect_timeout=10))
    client = NovaClient(real)
    tr = mod.AwsTranslator(client)
    done = {(r["id"], r["lang"]) for r in C.read_jsonl(OUT)}
    for rid in IDS:
        r = by_id[rid]
        loc, text = r["location"], r["text"]
        if loc not in C.HINTS:
            print(f"  주의: 위치 '{loc}' 가 위치별 용어 파일에 없음", flush=True)
        prev = C.previous(src, loc, rid)
        client.context = (f"위치: {loc}\n용어 목록:\n{C.term_list(text, loc, table)}\n\n"
                          f"앞 문장:\n{chr(10).join(prev) if prev else '(없음)'}")
        for lang in ("en", "th"):
            if (rid, lang) in done:
                continue
            client.log = []
            t = time.perf_counter()
            out = asyncio.run(tr.translate(text, lang))
            total = time.perf_counter() - t
            if a.dry:
                if lang == "en":
                    print(f"===== {rid} =====\n[지시문]\n{client.log[0]['system']}\n[보내는 글]\n{client.log[0]['user']}\n", flush=True)
                else:
                    print(f"[{rid} th 감싼 문장] {client.log[0]['sent']}\n", flush=True)
                continue
            o = old[lang][rid]
            rec = {"id": rid, "lang": lang, "location": loc, "text": text, "calls": client.log,
                   "sent": client.log[0]["sent"], "raw": client.log[-1]["raw"], "out": out,
                   "old_sent": o["sent"], "old_out": o["out"], "same_sent": o["sent"] == client.log[0]["sent"],
                   "sec_total": round(total, 3), "latencyMs": [c["latencyMs"] for c in client.log],
                   "in_tokens": sum(c["in"] for c in client.log), "out_tokens": sum(c["out"] for c in client.log)}
            OUT.parent.mkdir(exist_ok=True)
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"{rid} {lang} {total:.2f}초 | {out}", flush=True)
    if not a.dry:
        print(f"호출 {client.calls}번, 입력 {client.tok[0]} 출력 {client.tok[1]} 토큰, {client.cost():.5f}달러", flush=True)


if __name__ == "__main__":
    main()
