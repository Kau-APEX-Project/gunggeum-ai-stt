"""일반화 확인: 지시문·판정을 다듬을 때 보지 않은 채점용 문장(위치 10곳)으로 지금 서비스와 바꾼 구성을 견준다.
  문장: 채점용 말투 변형 67개(batch_variants_score.jsonl) + 처음 보는 이름이 든 새 문장 40개(batch_new_score.jsonl)
  지금 서비스: gunggeum-be develop 번역 코드(be_api) 그대로 Amazon Translate
  바꾼 구성 : 같은 서버 코드가 용어를 감싼 문장을 gunggeum-ai-stt luna_translate(빠른 처리)로 번역, None 이면 지금 서비스 결과를 씀

  python translate_general/gen_test.py --dry          보낼 글자·호출 수만 셈 (과금 없음)
  python translate_general/gen_test.py [--cap-chars 50000] [--cap-usd 0.1]
결과: translate_general/results/gen_test.jsonl — 문장·언어마다 바로 저장, 다시 돌리면 이어 함
계정: AWS_PROFILE=gungeum-team Translate, OpenAI 는 ~/.config/gungeum/openai.env (읽기만)
"""
import argparse
import asyncio
import json
import os
import sys
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
REPO = next(p for p in [HERE, *HERE.parents] if (p / "gunggeum_stt").is_dir() or (p / "gunggeum-ai-stt" / "gunggeum_stt").is_dir())
sys.path.insert(0, str(REPO if (REPO / "gunggeum_stt").is_dir() else REPO / "gunggeum-ai-stt"))
import notice_translate_eval as N  # noqa: E402
from gunggeum_stt import luna_translate as LT  # noqa: E402

OUT = HERE / "results" / "gen_test.jsonl"
PRICE = (0.20, 1.00)  # 빠른 처리, 달러 / 100만 토큰


class UrllibResponses:
    """openai 패키지 없이 Responses API 를 부르는 얇은 자리채움 (luna_translate 의 client.responses.create 꼴)"""

    def __init__(self, key, usage):
        self.key, self.usage = key, usage

    async def create(self, **kw):
        def go():
            req = urllib.request.Request("https://api.openai.com/v1/responses", json.dumps(kw).encode(),
                                         {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
            t = time.perf_counter()
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)
            self.usage.append({"in": res["usage"]["input_tokens"], "out": res["usage"]["output_tokens"],
                               "tier": res.get("service_tier"), "sec": round(time.perf_counter() - t, 3)})
            return "".join(c["text"] for o in res["output"] if o["type"] == "message" for c in o["content"] if c["type"] == "output_text")
        return types.SimpleNamespace(output_text=await asyncio.to_thread(go))


class Counting:
    def __init__(self, real, spent, cap):
        self.real, self.spent, self.cap, self.sent = real, spent, cap, []

    def translate_text(self, **kw):
        self.spent[0] += len(kw["Text"])
        if self.spent[0] > self.cap:
            raise SystemExit(f"Translate 글자 상한 {self.cap}자를 넘어 멈춤")
        self.sent.append(kw["Text"])
        return self.real.translate_text(**kw) if self.real else {"TranslatedText": kw["Text"]}


def rows():
    out = []
    for name, kind in (("batch_variants_score", "var"), ("batch_new_score", "new")):
        for l in (HERE / f"{name}.jsonl").open(encoding="utf-8"):
            r = json.loads(l)
            out.append({"id": r["id"], "kind": kind, "location": r["location"], "text": r["text"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--cap-chars", type=int, default=50000)
    ap.add_argument("--cap-usd", type=float, default=0.1)
    a = ap.parse_args()
    os.environ["TRANSLATE_PROVIDER"] = "aws"
    for k in ("TRANSLATE_TERM_MODE", "TRANSLATE_TERMS_PATH", "TRANSLATE_TERMINOLOGY"):
        os.environ.pop(k, None)
    mod = N.load(HERE / "be_api")
    items = rows()
    if a.dry:
        spent = [0]
        for r in items:
            for lang in ("en", "th"):
                asyncio.run(mod.AwsTranslator(Counting(None, spent, 10 ** 9)).translate(r["text"], lang))
        print(f"문장 {len(items)}개 × 2언어 | Translate 보낼 글자 약 {spent[0]}자 (약 {spent[0] * 15 / 1e6:.3f}달러) | "
              f"Luna 호출 {len(items) * 2}번 (약 {len(items) * 2 * 0.00014:.3f}달러)", flush=True)
        return
    import boto3
    print("AWS 계정 확인됨" if boto3.client("sts").get_caller_identity()["Account"] else "", flush=True)
    real = boto3.client("translate", region_name="ap-northeast-2")
    key = next(l.split("=", 1)[1].strip().strip("\"'") for l in (Path.home() / ".config/gungeum/openai.env").read_text().splitlines()
               if l.startswith("OPENAI_API_KEY="))
    done, spent, usd = set(), [0], 0.0
    if OUT.exists():
        for l in OUT.open(encoding="utf-8"):
            r = json.loads(l)
            done.add((r["id"], r["lang"]))
            spent[0] += sum(len(t) for t in r["translate_sent"])
            usd += sum(u["in"] * PRICE[0] + u["out"] * PRICE[1] for u in r["luna_usage"]) / 1e6
    with OUT.open("a", encoding="utf-8") as f:
        for r in items:
            for lang in ("en", "th"):
                if (r["id"], lang) in done:
                    continue
                c = Counting(real, spent, a.cap_chars)
                now = asyncio.run(mod.AwsTranslator(c).translate(r["text"], lang))
                wrapped, marks = mod.wrap_terms(r["text"], lang, mod.glossary())
                usage = []
                cl = types.SimpleNamespace(responses=UrllibResponses(key, usage))
                lun = asyncio.run(LT.luna_translate(wrapped, lang, client=cl))
                final = mod.unwrap_terms(lun, marks) if lun is not None else now
                usd += sum(u["in"] * PRICE[0] + u["out"] * PRICE[1] for u in usage) / 1e6
                rec = {"id": r["id"], "kind": r["kind"], "location": r["location"], "lang": lang, "src": r["text"],
                       "now": now, "translate_sent": c.sent, "luna_raw": lun, "fell_back": lun is None, "new": final,
                       "luna_usage": usage}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                if usd > a.cap_usd:
                    raise SystemExit(f"OpenAI 상한 {a.cap_usd}달러를 넘어 멈춤 ({usd:.4f})")
    print(f"끝. Translate {spent[0]}자 (약 {spent[0] * 15 / 1e6:.3f}달러), OpenAI 약 {usd:.4f}달러", flush=True)


if __name__ == "__main__":
    main()
