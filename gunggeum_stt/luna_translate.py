"""자막 번역: 서버가 용어를 감싼 한국어 문장을 Amazon Translate 대신 GPT-6 Luna로 번역한다.

서버(gunggeum-be translate.py)의 용어 감싸기(wrap_terms)·되돌리기(unwrap_terms)는 그대로 두고 번역기 자리만 바꾼다.
  wrapped, marks = wrap_terms(text_ko, lang, table)
  out = await luna_translate(wrapped, lang)          # None 이면 지금처럼 Translate 로 번역
  subtitle = unwrap_terms(out, marks)                 # 감싼 표시 → 그 언어 카드 표기

근거 (12/1 「해설 자막 번역: 틀리는 원인과 해결 방법」 보고서 — 이 저장소 밖 산학프로젝트/STT학습데이터/Benchmark/STT_번역_원인과_해결_보고서.md)
  해설 300문장 뜻 채점: 맞음 영어 168 → 291, 태국어 154 → 281 (Translate → Luna). 로마자 토막이 문장 짜임을 무너뜨리던
  오류(영어 59곳 → 4곳)와 같은 소리 다른 뜻 오류(57곳 → 2곳)가 함께 줄어듦.
  빠른 처리(service_tier fast)로 Luna 교정과 동시에 부르면 조용한 녹음 180문장에서 번역 단계 끝 열에 아홉 2.10초.

Luna 가 오류를 내거나, timeout 안에 답하지 않거나, 답 모양이 틀리거나, 번역문에 다른 언어 글자(한글·한자·키릴·베트남어 등)가
섞이면 None 을 돌려준다(그 문장은 서버가 Translate 로 번역). 키는 질문하기·luna_correct 와 같은 OPENAI_API_KEY.
"""
import asyncio
import json
import logging
import os
import re

log = logging.getLogger(__name__)

MODEL = "gpt-6-luna"
SERVICE_TIER = "fast"  # 빠른 처리(단가 2배). 12/1 측정: 한 번 열에 아홉 영어 1.89초·태국어 1.99초 (일반 처리 5.30·3.29초)
# 초. 늦으면 Translate 로 다시 번역하므로 말 끝 → 자막 최악은 받아쓰기 0.8 + 한도 + Translate 약 0.24 ≈ 3.04초.
# 12/1 녹음 180문장 중 교정이 안 바꾼 140문장에서 이 한도를 넘어 Luna 번역을 버리는 문장 19개 (3.0초면 1개지만 최악 4.04초)
TIMEOUT = 2.0
LANG = {"en": "영어", "th": "태국어"}
# 11/27·12/1 측정(STT학습데이터/Benchmark/luna_translate_eval.py WRAP_SYSTEM)과 같은 지시문
SYSTEM = ("너는 경복궁 해설 자막 번역기다. 한국어 문장을 {lang}로 자연스럽게 번역한다. "
          "<span translate=\"no\">…</span> 으로 감싼 부분은 표시와 안의 글자를 바꾸지 않고 번역문의 알맞은 자리에 그대로 둔다. "
          "문장에 없는 내용을 덧붙이거나 빼지 않는다. 번역문에 한국어를 남기지 않는다.")
SCHEMA = {"type": "object", "properties": {"translation": {"type": "string"}},
          "required": ["translation"], "additionalProperties": False}

# 서버의 연도 보호(wrap_years)는 Translate 가 연도를 바꾸는 문제를 막는 것. Luna 에 넘기면 '1915년'의 '년'을 남겨 한글이 섞임
YEAR_MARK = re.compile(r'<span translate="no">(\d{4})</span>')
# 번역문에 있으면 안 되는 글자: 한글, 한자·가나, 키릴, 베트남어 글자(라틴 확장 A·B와 추가 라틴).
# café 의 é 같은 기본 악센트 글자(U+00C0~00FF)는 영어에도 쓰여 거르지 않음 (해설 U191)
OTHER = re.compile(r"[㄰-㆏가-힣぀-ヿ一-鿿Ѐ-ӿĀ-ɏḀ-ỿ]")
THAI = re.compile(r"[฀-๿]")
# 뜻을 풀이하려고 괄호·따옴표 안에 홀로 둔 한자 "(禮)", "“八”" 는 섞인 글자로 보지 않음 (해설 U038·U300).
# 낱말 속에 섞인 한자("ถูก拆ออก")는 그대로 걸림
HANJA_NOTE = re.compile(r"[(\"“「]\s*[一-鿿]+\s*[)\"”」]")

_client = None


def make_client():
    """서버의 OPENAI_API_KEY 로 비동기 클라이언트를 만든다. 다시 시도하지 않음(늦으면 Translate 로 번역)"""
    from openai import AsyncOpenAI
    return AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=TIMEOUT, max_retries=0)


YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")


def clean(out: str, lang: str, text: str = "") -> bool:
    """번역문에 다른 언어 글자가 섞이지 않았고(영어에 태국 문자도 안 됨), 원문의 네 자리 연도가 모두 남았는가.
    연도 보호 표시를 떼고 보내므로 Luna 가 연도를 바꾸면(태국 불기 등) 여기서 거름"""
    if any(y not in out for y in YEAR.findall(text)):
        return False
    out = HANJA_NOTE.sub("", out)
    return not OTHER.search(out) and not (lang == "en" and THAI.search(out))


async def luna_translate(text: str, lang: str, client=None, timeout: float = TIMEOUT) -> str | None:
    """서버가 용어를 감싼 한국어 문장(text)을 lang('en'|'th')으로 번역. 감싼 표시는 남긴 채 돌려줌. 실패하면 None"""
    global _client
    try:
        if client is None:  # 키·패키지가 없어 만들지 못해도 아래 except 로 None
            _client = _client or make_client()
            client = _client
        res = await asyncio.wait_for(client.responses.create(
            model=MODEL, reasoning={"effort": "none"}, service_tier=SERVICE_TIER, max_output_tokens=600,
            instructions=SYSTEM.format(lang=LANG[lang]), input=YEAR_MARK.sub(r"\1", text),
            text={"format": {"type": "json_schema", "name": "out", "schema": SCHEMA, "strict": True}}), timeout)
        # 같은 JSON 이 두 번 이어 붙어 올 때가 있어 첫 객체만 읽음 (luna_correct 와 같음)
        out = json.JSONDecoder().raw_decode(res.output_text.strip())[0]["translation"].strip()
    except Exception as e:
        log.warning("Luna 번역 실패, Translate 로 번역함: %r", e)
        return None
    if not out or not clean(out, lang, text):
        log.warning("Luna 번역문이 비었거나 다른 언어 글자가 섞였거나 연도가 바뀌어 Translate 로 번역함: %r", out[:80])
        return None
    return out
