"""번역 앞 단계 시험: Luna 교정 호출 하나가 교정문과 함께 '번역기에 넣을 한국어 문장'을 내고, 그 문장을
지금 서버 번역 코드(gunggeum-be develop 사본 be_api, Amazon Translate + 용어 감싸기)로 영어·태국어로 옮긴다.

Luna 에 주는 것: 위치, 그 위치 용어와 문장 속 용어(용어 표의 영어 풀이를 뜻으로 붙임), 같은 위치의 앞 문장 2개, 문장.
Luna 가 내는 것: {"corrected": 교정문(해설사 화면용, 11/22 교정 규칙 그대로), "for_translation": 번역기에 넣을 한국어}
  for_translation 에서 용어 표에 없는 사람·나라·사건·책·기관 이름은 [[한글|로마자]] 로 표시 → 번역 제외로 감싸 그대로 둠.

  python translate_general/ctx_eval.py --side tune [--limit N] [--dry] [--cap 0.5] [--tcap 200000]
  python translate_general/ctx_eval.py --cer [--dry] [--cap 0.2]      조용한 녹음 180문장: 교정 글자 오류율이 3.20% 그대로인지
결과: translate_general/results/ctx_<side>.jsonl (문장마다 Luna 답, 지금 서버 번역, 새 방식 번역), cer_quiet.jsonl
키: OpenAI 는 ~/.config/gungeum/openai.env 를 읽기만 함, AWS 는 AWS_PROFILE(gungeum-team) 로 Translate 만 부름.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))
import luna_translate_eval as L  # noqa: E402  (responses·비용 상한·조용한 녹음 입력·글자 오류율을 그대로 씀)
import notice_translate_eval as N  # noqa: E402

OUT = HERE / "results"
HINTS = json.loads((next(p / "gunggeum_stt" for p in Path(__file__).resolve().parents if (p / "gunggeum_stt").is_dir()) / "data" / "hints_by_location.json").read_text(encoding="utf-8"))
MARK = re.compile(r"\[\[([^\[\]|]+)\|([^\[\]|]+)\]\]")

SYSTEM = (
    "너는 경복궁 해설 자막을 만드는 서버의 한 단계다. 해설사가 관람객에게 한 말을 음성 인식으로 받아 적은 한국어 문장을 받아 두 가지를 낸다.\n"
    "corrected: 용어 목록에 있는 말이 소리가 비슷한 다른 말로 잘못 받아써졌으면 목록의 표기로 고친 문장. "
    "그 밖의 낱말, 띄어쓰기, 문장부호, 숫자는 바꾸지 않는다. 고칠 것이 없으면 문장을 그대로 낸다.\n"
    "for_translation: corrected 를 외국어 기계 번역기에 넣기 좋게 다시 쓴 한국어 문장. 번역기는 조선 궁궐에 대해 모르므로 다음을 지킨다.\n"
    "1) 사실, 숫자, 연도, 이름은 빼거나 더하지 않는다. 앞 문장은 누가 무엇을 말하는지 판단하는 데만 쓰고 내용을 옮겨 오지 않는다.\n"
    "2) 군말, 더듬어 되풀이한 말, 고쳐 말하기 전의 말은 뺀다. 관람객에게 묻는 말과 말투(높임, 어린이에게 하는 말투)는 남긴다.\n"
    "3) 용어 목록에 있는 말이 이름이나 명사로 쓰였으면 글자를 바꾸지 않는다.\n"
    "4) 용어 목록의 한자어가 '하다', '되다'와 붙어 서술어로 쓰였으면, 그 뜻을 누구나 아는 쉬운 한국어 서술어로 풀어 쓴다. "
    "예: 중건하면서 → 다시 지으면서. 임금이나 왕실에 대한 말이면 높임을 살린다.\n"
    "5) 용어 목록에 없는 사람, 나라, 사건, 책, 기관 이름은 [[한글 이름|로마자 표기]] 로 표시한다. 한국 이름은 국어의 로마자 표기법(사람 이름은 성 다음 띄어 쓰기)을, "
    "외국 사람이나 나라는 그쪽에서 쓰는 표기를 쓴다. 이름만으로 어떤 사람인지 알기 어려우면 표시 앞에 임금, 왕비, 세자, 신하, 학자 같은 신분을 나타내는 말을 붙인다.\n"
    "6) 같은 소리의 다른 뜻으로 읽힐 수 있는 한자어 일반 낱말은 문맥에 맞는 쉬운 말로 바꾼다."
)
SCHEMA = {"type": "object", "properties": {"corrected": {"type": "string"}, "for_translation": {"type": "string"}},
          "required": ["corrected", "for_translation"], "additionalProperties": False}


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).open(encoding="utf-8") if l.strip()] if Path(p).exists() else []


def load_rows(side):
    """[(kind, id, location, text, src_id)] 원문·말투 변형·새 문장. 시험 제작에서 고치기로 한 줄은 뺌"""
    src = read_jsonl(HERE / "src300.jsonl")
    rows = [("orig", r["id"], r["location"], r["text"], r["id"]) for r in src if r["side"] == side]
    var = [r for r in read_jsonl(HERE / "pilot_variants.jsonl") if r["src_id"] not in ("U073", "U091")]
    for name in ("batch_variants_tune_a", "batch_variants_tune_b", "batch_variants_score"):
        var += read_jsonl(HERE / f"{name}.jsonl")
    rows += [("var", r["id"], r["location"], r["text"], r["src_id"]) for r in var if r["side"] == side]
    new = [r for r in read_jsonl(HERE / "pilot_new.jsonl") if r["id"] != "N008"]
    for name in ("batch_new_tune", "batch_new_score"):
        new += read_jsonl(HERE / f"{name}.jsonl")
    rows += [("new", r["id"], r["location"], r["text"], None) for r in new if r["side"] == side]
    return rows, src


def previous(src, location, src_id, k=2):
    """같은 위치의 앞 문장 k개 (새 문장은 그 위치의 마지막 k개)"""
    same = [r for r in src if r["location"] == location]
    if src_id:
        i = next(i for i, r in enumerate(same) if r["id"] == src_id)
        return [r["text"] for r in same[max(0, i - k):i]]
    return [r["text"] for r in same[-k:]]


def term_list(text, location, table):
    """그 위치 용어 + 문장 속 용어(두 글자 이상). 용어 표의 영어 표기에 괄호 풀이가 있으면 뜻으로 붙임"""
    names = list(HINTS.get(location, []))
    names += [k for k in sorted(table, key=len, reverse=True) if len(k) >= 2 and k in text and k not in names]
    out = []
    for k in names:
        gloss = re.findall(r"\(([^)]*)\)", table.get(k, {}).get("en", ""))
        out.append(f"{k} — {gloss[0]}" if gloss else k)
    return "\n".join(out)


def ask(text, location, prev, table, cap):
    user = (f"위치: {location}\n용어 목록:\n{term_list(text, location, table)}\n\n"
            f"앞 문장:\n{chr(10).join(prev) if prev else '(없음)'}\n\n문장: {text}")
    d, sec = L.responses(SYSTEM, user, SCHEMA, cap)
    return d["corrected"].strip(), d["for_translation"].strip(), sec


def to_wrapped(ft):
    """[[한글|로마자]] → 번역 제외 표시(서버 unwrap_terms 가 표시 안 글자를 그대로 남김)"""
    return MARK.sub(lambda m: f'<span translate="no">{m.group(2).strip()}</span>', ft)


def run_side(a, mod, table):
    rows, src = load_rows(a.side)
    if a.limit:
        rows = rows[:a.limit]
    print(f"{a.side}: 원문 {sum(r[0] == 'orig' for r in rows)} · 변형 {sum(r[0] == 'var' for r in rows)} · 새 문장 {sum(r[0] == 'new' for r in rows)}", flush=True)
    real = None
    if not a.dry:
        import boto3
        print("AWS 계정", boto3.client("sts").get_caller_identity()["Account"], flush=True)
        real = boto3.client("translate", region_name="ap-northeast-2")
    client = N.Client(real, {})
    tr = mod.AwsTranslator(client)

    def luna_one(r):
        kind, rid, loc, text, sid = r
        if a.dry:
            return text, text, 0.0
        return ask(text, loc, previous(src, loc, sid), table, a.cap)

    with ThreadPoolExecutor(4) as ex:
        lunas = list(ex.map(luna_one, rows))
    print(f"Luna {len(rows)}번 | {L.cost():.4f}달러", flush=True)
    out = []
    for r, (cor, ft, sec) in zip(rows, lunas):
        kind, rid, loc, text, sid = r
        rec = {"kind": kind, "id": rid, "src_id": sid, "location": loc, "text": text, "corrected": cor,
               "for_translation": ft, "marks": MARK.findall(ft), "luna_sec": round(sec, 3)}
        for lang in ("en", "th"):
            rec[f"now_{lang}"] = asyncio.run(tr.translate(text, lang))
            rec[f"ctx_{lang}"] = asyncio.run(tr.translate(to_wrapped(ft), lang))
            if client.chars > a.tcap:
                raise SystemExit(f"Translate 글자 상한 {a.tcap}자를 넘어 멈춤")
        out.append(rec)
    print(f"Translate 보낸 글자 {client.chars}자 (약 {client.chars * 15 / 1e6:.3f}달러)" + (" — 세기만 함" if a.dry else ""), flush=True)
    OUT.mkdir(exist_ok=True)  # --dry 는 번역 자리에 원문이 그대로 든 파일(채점 코드 점검용)
    with (OUT / f"ctx_{a.side}{'_dry' if a.dry else ''}.jsonl").open("w", encoding="utf-8") as f:
            for rec in out:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def run_cer(a, table):
    rows = L.inputs("quiet", "B")  # 11/22 결과의 서버 교정 단계 문장 (Transcribe + 위치별 단어집 → 서버 교정)
    print(f"조용한 녹음 {len(rows)}문장", flush=True)
    if a.dry:
        return
    def one(x):
        cond, rid, text, loc, ref = x
        cor, ft, sec = ask(text, loc, [], table, a.cap)
        return {"id": rid, "location": loc, "input": text, "ref": ref, "corrected": cor, "for_translation": ft, "sec": round(sec, 3)}
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, rows))
    OUT.mkdir(exist_ok=True)
    with (OUT / "cer_quiet.jsonl").open("w", encoding="utf-8") as f:
        for r in res:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    secs = sorted(r["sec"] for r in res)
    print(f"글자 오류율: 넣은 문장 {L.cer(res, 'input')}% → 교정 {L.cer(res, 'corrected')}% (교정만 하던 Luna 3.20%) | "
          f"평균 {sum(secs) / len(secs):.2f}초, p90 {secs[int(len(secs) * 0.9)]:.2f}초 | {L.cost():.4f}달러", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", choices=["tune", "score"])
    ap.add_argument("--cer", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--cap", type=float, default=0.5, help="OpenAI 비용 상한(달러)")
    ap.add_argument("--tcap", type=int, default=200000, help="Translate 글자 상한")
    a = ap.parse_args()
    os.environ.setdefault("TRANSLATE_PROVIDER", "aws")
    for k in ("TRANSLATE_TERM_MODE", "TRANSLATE_TERMS_PATH", "TRANSLATE_TERMINOLOGY"):
        os.environ.pop(k, None)
    mod = N.load(HERE / "be_api")
    table = mod.glossary()
    if a.cer:
        run_cer(a, table)
    if a.side:
        run_side(a, mod, table)


if __name__ == "__main__":
    main()
