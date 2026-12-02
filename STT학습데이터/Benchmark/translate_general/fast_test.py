"""OpenAI 빠른 처리(service_tier="fast") 지연 시험: 서버가 용어를 감싼 문장을 GPT-6 Luna가 번역할 때(11/27 '서버 용어 고정 +
Luna 번역'과 같은 지시문·설정), 일반 처리와 빠른 처리의 한 번 호출 시간을 번갈아 불러 견준다.

  python translate_general/fast_test.py [--limit N] [--cap 0.05]
결과: translate_general/results/fast_test.jsonl — 한 건마다 바로 저장, 다시 돌리면 이어 하기.
  sec = 요청을 보내고 답을 다 받을 때까지(초), tier_got = 응답에 찍힌 실제 처리 방식(fast 가 내려가면 default)
키: ~/.config/gungeum/openai.env 의 OPENAI_API_KEY 를 읽기만 함 (안기겸 OpenAI 키). 한 번에 하나씩 차례로 부름.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import luna_translate_eval as L  # noqa: E402  (WRAP_SYSTEM·WRAP_SCHEMA·LANG — 11/27 과 같은 지시문)
import notice_translate_eval as N  # noqa: E402

OUT = HERE / "results" / "fast_test.jsonl"
PRICE = {"default": (0.10, 0.50), "fast": (0.20, 1.00)}  # 달러 / 100만 토큰 (입력, 출력)
_key = None


def key():
    """OpenAI 키. 실제로 부를 때만 읽어, 결과만 다시 보는 명령(e2e_fast.py --report 등)은 키 파일 없이도 돎"""
    global _key
    if _key is None:
        _key = next(l.split("=", 1)[1].strip().strip("\"'") for l in (Path.home() / ".config/gungeum/openai.env").read_text().splitlines()
                    if l.startswith("OPENAI_API_KEY="))
    return _key


def call(text, lang, tier):
    body = {"model": "gpt-6-luna", "reasoning": {"effort": "none"}, "max_output_tokens": 600,
            "instructions": L.WRAP_SYSTEM.format(lang=L.LANG[lang]), "input": text,
            "text": {"format": {"type": "json_schema", "name": "out", "schema": L.WRAP_SCHEMA, "strict": True}}}
    if tier == "fast":
        body["service_tier"] = "fast"
    req = urllib.request.Request("https://api.openai.com/v1/responses", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {key()}"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"OpenAI 오류 {e.code}: {e.read()[:300]!r}")
    sec = time.perf_counter() - t
    txt = "".join(c["text"] for o in res["output"] if o["type"] == "message" for c in o["content"] if c["type"] == "output_text")
    return json.JSONDecoder().raw_decode(txt.strip())[0]["translation"].strip(), sec, res.get("service_tier"), res["usage"]


class Client:
    """서버 AwsTranslator 의 translate_text 자리에 Luna 를 끼우고 호출 기록을 남김"""

    def __init__(self, tier):
        self.tier, self.calls = tier, []

    def translate_text(self, Text, SourceLanguageCode, TargetLanguageCode, **_kw):
        out, sec, got, usage = call(Text, TargetLanguageCode, self.tier)
        self.calls.append({"sent": Text, "raw": out, "sec": round(sec, 3), "tier_got": got,
                           "in": usage["input_tokens"], "out": usage["output_tokens"]})
        return {"TranslatedText": out}


def main():
    import asyncio
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--cap", type=float, default=0.05)
    a = ap.parse_args()
    mod = N.load(HERE / "be_api")
    # 문장: 번호 표시 시험과 같은 다듬기용 30문장 (용어가 많은 문장 위주)
    ids = list(dict.fromkeys(json.loads(l)["id"] for l in (HERE / "results" / "ntag_test.jsonl").open(encoding="utf-8")))
    src = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "src300.jsonl").open(encoding="utf-8")}
    ids = ids[:a.limit] if a.limit else ids
    done, spent = set(), 0.0
    if OUT.exists():
        for l in OUT.open(encoding="utf-8"):
            r = json.loads(l)
            done.add((r["id"], r["lang"], r["tier"]))
            spent += sum(c["in"] * PRICE[r["tier"]][0] + c["out"] * PRICE[r["tier"]][1] for c in r["calls"]) / 1e6
    with OUT.open("a", encoding="utf-8") as f:
        for k, i in enumerate(ids):
            for lang in ("en", "th"):
                order = ("default", "fast") if (k + (lang == "th")) % 2 == 0 else ("fast", "default")  # 번갈아 먼저 부름
                for tier in order:
                    if (i, lang, tier) in done:
                        continue
                    c = Client(tier)
                    final = asyncio.run(mod.AwsTranslator(c).translate(src[i]["text"], lang))
                    spent += sum(x["in"] * PRICE[tier][0] + x["out"] * PRICE[tier][1] for x in c.calls) / 1e6
                    rec = {"id": i, "lang": lang, "tier": tier, "src": src[i]["text"], "final": final, "calls": c.calls,
                           "sec_first": c.calls[0]["sec"], "tier_got": c.calls[0]["tier_got"]}
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
                    if spent > a.cap:
                        raise SystemExit(f"비용 상한 {a.cap}달러를 넘어 멈춤 ({spent:.4f}달러)")
    print(f"끝. 비용 약 {spent:.4f}달러", flush=True)


if __name__ == "__main__":
    main()
