import asyncio
import json
import sys
import types

import pytest

from gunggeum_stt import luna_translate as lt

# 서버(gunggeum-be translate.py wrap_terms·wrap_years)가 감싼 꼴 그대로
WRAPPED = ('<span translate="no">1890</span>년에 <span translate="no">Sinjeongwanghu</span>가 승하하자 '
           '<span translate="no">Binjeon</span>은 <span translate="no">Taewonjeon</span>에 설치됐습니다.')
EN = ('In 1890, when <span translate="no">Sinjeongwanghu</span> passed away, the <span translate="no">Binjeon</span> '
      'was set up in <span translate="no">Taewonjeon</span>.')
TH = ('ในปี 1890 เมื่อ <span translate="no">Sinjeongwanghu</span> สวรรคต <span translate="no">Binjeon</span> '
      'ได้ถูกจัดตั้งขึ้นที่ <span translate="no">Taewonjeon</span>')


class FakeResponses:
    """Responses API 자리에 끼우는 가짜. 받은 요청을 남기고 정해 둔 답(또는 예외)을 냄"""

    def __init__(self, output_text=None, error=None, delay=0.0):
        self.output_text, self.error, self.delay = output_text, error, delay
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return types.SimpleNamespace(output_text=self.output_text)


def client(**kw):
    return types.SimpleNamespace(responses=FakeResponses(**kw))


def answer(text):
    return json.dumps({"translation": text}, ensure_ascii=False)


async def test_returns_translation_with_marks_kept():
    """감싼 표시는 그대로 돌려줌 → 서버 unwrap_terms 가 카드 표기로 바꿈"""
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=answer(EN))) == EN


async def test_request_settings():
    """12/1 빠른 처리 측정(STT학습데이터/Benchmark/translate_general/e2e_fast.py)과 같은 설정.
    단 연도 표시는 떼고 보냄(측정 때는 붙여 보냈음) — test_year_marks_removed_before_sending"""
    c = client(output_text=answer(TH))
    await lt.luna_translate(WRAPPED, "th", client=c)
    (kw,) = c.responses.calls
    assert kw["model"] == "gpt-6-luna"
    assert kw["reasoning"] == {"effort": "none"}
    assert kw["service_tier"] == "fast"
    assert kw["instructions"] == lt.SYSTEM.format(lang="태국어")
    fmt = kw["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["required"] == ["translation"]


async def test_year_marks_removed_before_sending():
    """연도 보호 표시는 Translate 용. Luna 에 넘기면 '년'을 한국어로 남겨 태국어 자막에 섞였음(12/1, 2문장)"""
    c = client(output_text=answer(EN))
    await lt.luna_translate(WRAPPED, "en", client=c)
    (kw,) = c.responses.calls
    assert kw["input"].startswith("1890년에 ")
    assert '<span translate="no">Sinjeongwanghu</span>' in kw["input"]  # 용어 표시는 그대로


async def test_changed_year_returns_none():
    """연도 표시를 떼고 보내므로 Luna 가 연도를 바꾸면(태국 불기 2433 등) 버림 → Translate 로 번역"""
    th_buddhist = TH.replace("1890", "2433")
    assert await lt.luna_translate(WRAPPED, "th", client=client(output_text=answer(th_buddhist))) is None


async def test_doubled_json_reads_first():
    out = answer(EN)
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=out + out)) == EN


@pytest.mark.parametrize("bad", [
    "ในปี 1890 เมื่อ 신정왕후 สวรรคต",                 # 한글이 남음
    "ในปี 1926 ยองชุมุน ถูก拆ออก",                      # 한자
    "ในปี 1993 พบ ยูгу ที่โรงแรม",                      # 키릴 문자
    "… được trang trí lộng lẫy bằng cách ghép nhiều …",  # 베트남어
])
async def test_other_script_returns_none(bad):
    """언어가 섞인 번역은 버림 → 서버가 Translate 로 번역"""
    assert await lt.luna_translate(WRAPPED, "th", client=client(output_text=answer(bad))) is None


@pytest.mark.parametrize("lang, ok", [
    ("en", "Jibokjae has been renovated as a book café."),                      # 영어에도 쓰는 악센트 글자 (해설 U191)
    ("th", "อิน (仁) อึย (義) เย (禮) จี (智) และชิน (信)"),                       # 괄호 속 한자 풀이 (해설 U038)
    ("th", "มีรูปทรงคล้ายอักษรจีน “八” ส่วน อูจินกักจิบุง"),                       # 따옴표 속 한자 (해설 U300)
])
async def test_explanatory_marks_kept(lang, ok):
    """뜻을 풀이하려고 괄호·따옴표 안에 홀로 둔 한자, 영어 낱말의 악센트는 섞인 글자로 보지 않음"""
    no_year = '<span translate="no">Jibokjae</span>는 작은 도서관으로 고쳤습니다.'  # 연도 검사와 섞이지 않게
    assert await lt.luna_translate(no_year, lang, client=client(output_text=answer(ok))) == ok


async def test_thai_in_english_returns_none():
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=answer(TH))) is None


async def test_error_returns_none():
    assert await lt.luna_translate(WRAPPED, "en", client=client(error=RuntimeError("429"))) is None


async def test_slow_answer_returns_none():
    c = client(output_text=answer(EN), delay=0.5)
    assert await lt.luna_translate(WRAPPED, "en", client=c, timeout=0.05) is None


async def test_broken_or_empty_answer_returns_none():
    for out in ["번역입니다", json.dumps({"translation": "  "})]:
        assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=out)) is None


async def test_no_key_returns_none(monkeypatch):
    """기본 클라이언트를 만들다 실패해도(키 없음·패키지 없음) 예외 대신 None"""
    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=lambda **kw: None))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(lt, "_client", None)
    assert await lt.luna_translate(WRAPPED, "en") is None


def test_timeout_keeps_worst_case_near_3s():
    """늦으면 Translate 로 다시 번역하므로 최악은 받아쓰기 0.8 + 한도 + Translate 약 0.24초.
    한도 2초면 약 3.04초 (12/1 녹음 180문장 중 교정이 안 바꾼 140문장에서 Luna 번역을 버리는 문장 19개)"""
    assert lt.TIMEOUT == 2.0


def test_default_client_uses_server_key_without_retries(monkeypatch):
    made = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kw):
            made.update(kw)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    lt.make_client()
    assert made["api_key"] == "test-key" and made["max_retries"] == 0
