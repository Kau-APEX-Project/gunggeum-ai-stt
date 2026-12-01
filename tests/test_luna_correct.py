import asyncio
import json
import sys
import types

from gunggeum_stt import luna_correct as lc

TERMS = ["임진왜란", "근정전"]
HEARD = "임진왜한테 소실됐다가 다시 지었습니다"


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


async def test_returns_corrected_sentence():
    c = client(output_text=json.dumps({"corrected": "임진왜란에 소실됐다가 다시 지었습니다"}, ensure_ascii=False))
    assert await lc.luna_correct(HEARD, TERMS, client=c) == "임진왜란에 소실됐다가 다시 지었습니다"


async def test_request_matches_measured_settings():
    """11/22 측정(slm_correct_eval.py --openai gpt-6-luna --force-format)과 같은 요청"""
    c = client(output_text=json.dumps({"corrected": HEARD}, ensure_ascii=False))
    await lc.luna_correct(HEARD, TERMS, client=c)
    (kw,) = c.responses.calls
    assert kw["model"] == "gpt-6-luna"
    assert kw["reasoning"] == {"effort": "none"}
    assert kw["max_output_tokens"] == 256
    assert kw["instructions"] == lc.SYSTEM
    assert kw["input"] == f"용어 목록: 임진왜란, 근정전\n문장: {HEARD}"
    fmt = kw["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["required"] == ["corrected"]


async def test_request_uses_fast_tier():
    """번역과 동시에 돌려도 3초 안에 들도록 빠른 처리로 부름 (12/1 측정: 교정 열에 아홉 1.81초)"""
    c = client(output_text=json.dumps({"corrected": HEARD}, ensure_ascii=False))
    await lc.luna_correct(HEARD, TERMS, client=c)
    (kw,) = c.responses.calls
    assert kw["service_tier"] == "fast"


async def test_doubled_json_reads_first():
    """같은 JSON 이 두 번 이어 붙어 올 때 (gunggeum-be ask.py llm_json 과 같은 처리)"""
    one = json.dumps({"corrected": "임진왜란에 소실됐다가 다시 지었습니다"}, ensure_ascii=False)
    assert await lc.luna_correct(HEARD, TERMS, client=client(output_text=one + one)) == "임진왜란에 소실됐다가 다시 지었습니다"


async def test_error_keeps_input():
    c = client(error=RuntimeError("429"))
    assert await lc.luna_correct(HEARD, TERMS, client=c) == HEARD


async def test_slow_answer_keeps_input():
    c = client(output_text=json.dumps({"corrected": "늦은 답"}, ensure_ascii=False), delay=0.5)
    assert await lc.luna_correct(HEARD, TERMS, client=c, timeout=0.05) == HEARD


async def test_broken_or_empty_answer_keeps_input():
    for out in ["고친 문장입니다", json.dumps({"corrected": "  "})]:
        assert await lc.luna_correct(HEARD, TERMS, client=client(output_text=out)) == HEARD


async def test_no_terms_skips_call():
    c = client(output_text=json.dumps({"corrected": "바뀜"}, ensure_ascii=False))
    assert await lc.luna_correct(HEARD, [], client=c) == HEARD
    assert c.responses.calls == []


async def test_no_key_keeps_input(monkeypatch):
    """기본 클라이언트를 만들다 실패해도(키 없음·패키지 없음) 예외 대신 받은 문장"""
    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=lambda **kw: None))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(lc, "_client", None)
    assert await lc.luna_correct(HEARD, TERMS) == HEARD


def test_default_client_uses_server_key_without_retries(monkeypatch):
    made = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kw):
            made.update(kw)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    lc.make_client()
    assert made["api_key"] == "test-key" and made["max_retries"] == 0
