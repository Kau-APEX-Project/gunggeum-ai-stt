"""번역 기준선: 해설 300문장을 같은 날 같은 조건으로 두 방식 번역한다 (영어·태국어).
  plain : 한국어 문장을 아무 처리 없이 Amazon Translate 에 넣음 (Translate 자체의 실력)
  server: gunggeum-be develop(131bf48) 서버 번역 코드 그대로 (용어 감싸기·연도 보호·되돌리기 = 지금 서비스)

  python translate_general/baseline.py [--limit N] [--cap 110000]
결과: translate_general/results/baseline300.jsonl — 한 건(문장·언어·방식) 받을 때마다 바로 덧붙여 저장.
      다시 실행하면 이미 저장된 건은 건너뛴다(이어 하기).
계정: AWS_PROFILE=gungeum-team 의 Amazon Translate(서울)만 부른다. 보낸 글자 합이 --cap 을 넘으면 멈춘다.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import notice_translate_eval as N  # noqa: E402

OUT = HERE / "results" / "baseline300.jsonl"


class Counting:
    """boto3 translate 를 감싸 보낸 글자와 실제로 보낸 글을 기록 (서버 코드가 한 문장에 여러 번 부를 수 있음)"""

    def __init__(self, real, cap, spent):
        self.real, self.cap, self.spent, self.sent = real, cap, spent, []

    def translate_text(self, **kw):
        n = len(kw["Text"])
        if self.spent[0] + n > self.cap:
            raise SystemExit(f"글자 상한 {self.cap}자에 닿아 멈춤 (지금까지 {self.spent[0]}자)")
        self.spent[0] += n
        self.sent.append(kw["Text"])
        return self.real.translate_text(**kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--cap", type=int, default=110000)
    a = ap.parse_args()
    os.environ["TRANSLATE_PROVIDER"] = "aws"
    for k in ("TRANSLATE_TERM_MODE", "TRANSLATE_TERMS_PATH", "TRANSLATE_TERMINOLOGY"):
        os.environ.pop(k, None)
    mod = N.load(HERE / "be_api")
    import boto3
    print("AWS 계정", boto3.client("sts").get_caller_identity()["Account"], flush=True)
    real = boto3.client("translate", region_name="ap-northeast-2")

    src = [json.loads(l) for l in (HERE / "src300.jsonl").open(encoding="utf-8")]
    if a.limit:
        src = src[:a.limit]
    done = set()
    if OUT.exists():
        for l in OUT.open(encoding="utf-8"):
            r = json.loads(l)
            done.add((r["id"], r["lang"], r["way"]))
    spent = [sum(len(t) for l in OUT.open(encoding="utf-8") for t in json.loads(l)["sent"]) if OUT.exists() else 0]
    print(f"이미 저장 {len(done)}건, 지금까지 보낸 글자 {spent[0]}", flush=True)

    with OUT.open("a", encoding="utf-8") as f:
        for r in src:
            for lang in ("en", "th"):
                for way in ("plain", "server"):
                    if (r["id"], lang, way) in done:
                        continue
                    c = Counting(real, a.cap, spent)
                    t = time.perf_counter()
                    if way == "plain":
                        out = c.translate_text(Text=r["text"], SourceLanguageCode="ko", TargetLanguageCode=lang)["TranslatedText"]
                    else:
                        out = asyncio.run(mod.AwsTranslator(c).translate(r["text"], lang))
                    rec = {"id": r["id"], "location": r["location"], "side": r["side"], "lang": lang, "way": way,
                           "src": r["text"], "sent": c.sent, "out": out, "sec": round(time.perf_counter() - t, 3)}
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
    print(f"끝. 보낸 글자 합 {spent[0]}자 (약 {spent[0] * 15 / 1e6:.3f}달러)", flush=True)


if __name__ == "__main__":
    main()
