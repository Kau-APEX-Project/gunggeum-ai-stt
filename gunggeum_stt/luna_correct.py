"""받아쓰기 보정: 서버 교정(postcorrect) 뒤에 GPT-6 Luna로 한 번 더 고친다.

11/22 측정(STT학습데이터/Benchmark/slm_correct_eval.py --openai gpt-6-luna --force-format)과 같은 지시문·설정이다
(빠른 처리 service_tier="fast" 만 12/1에 더함 — luna_translate 와 동시에 부르기 위해).
  추론 끔, 답은 {"corrected": "..."} JSON 한 칸으로 강제, 입력은 위치별 용어 목록 + 서버 교정을 거친 문장.
  조용한 녹음 180문장: 글자 오류율 3.74% → 3.20%, 전각 이름 인식률 96.2% → 98.5%,
  소음·현장 10개 조건 모두 서버 교정만 할 때보다 같거나 좋음. 문장당 평균 1.74초, p90 1.98초.

Luna가 오류를 내거나, timeout 안에 답하지 않거나, 답 모양이 틀리면 받은 문장을 그대로 돌려준다(자막은 서버 교정본으로 나감).
키는 질문하기(ask.py)와 같은 OPENAI_API_KEY 를 쓴다. openai 패키지는 기본 클라이언트를 만들 때만 가져온다.

  text_ko = postcorrect.correct(postcorrect.apply_corrections(text_ko), terms)
  text_ko = await luna_correct(text_ko, terms)
"""
import asyncio
import json
import logging
import os

log = logging.getLogger(__name__)

MODEL = "gpt-6-luna"
TIMEOUT = 3.0  # 초. 측정 p90 1.98초를 보고 잡은 값
# OpenAI 빠른 처리(단가 2배). luna_translate 와 동시에 불러도 3초 안에 들게 함
# (12/1 조용한 녹음 180문장: 교정 열에 아홉 1.81초, 글자 오류율 3.15% — 일반 처리 3.20%와 같은 수준)
SERVICE_TIER = "fast"
SYSTEM = ("너는 경복궁 해설을 음성 인식한 문장을 고치는 교정기다. "
          "용어 목록에 있는 말이 소리가 비슷한 다른 말로 잘못 받아써졌으면 목록의 표기로 고친다. "
          "그 밖의 낱말, 띄어쓰기, 문장부호, 숫자는 바꾸지 않는다. 고칠 것이 없으면 문장을 그대로 낸다. "
          "설명 없이 고친 문장 한 줄만 출력한다.")
SCHEMA = {"type": "object", "properties": {"corrected": {"type": "string"}},
          "required": ["corrected"], "additionalProperties": False}

_client = None


def make_client():
    """서버의 OPENAI_API_KEY 로 비동기 클라이언트를 만든다. 다시 시도하지 않음(늦으면 서버 교정본을 씀)"""
    from openai import AsyncOpenAI
    return AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=TIMEOUT, max_retries=0)


async def luna_correct(text_ko: str, terms: list[str], client=None, timeout: float = TIMEOUT) -> str:
    """서버 교정을 거친 한 문장을 위치별 용어 목록(terms)으로 고친다. 실패하면 text_ko 그대로"""
    global _client
    if not terms or not text_ko.strip():
        return text_ko
    try:
        if client is None:  # 키·패키지가 없어 만들지 못해도 아래 except 로 받은 문장을 돌려줌
            _client = _client or make_client()
            client = _client
        res = await asyncio.wait_for(client.responses.create(
            model=MODEL, reasoning={"effort": "none"}, service_tier=SERVICE_TIER, max_output_tokens=256, instructions=SYSTEM,
            input=f"용어 목록: {', '.join(terms)}\n문장: {text_ko}",
            text={"format": {"type": "json_schema", "name": "out", "schema": SCHEMA, "strict": True}}), timeout)
        # 같은 JSON 이 두 번 이어 붙어 올 때가 있어 첫 객체만 읽음 (gunggeum-be ask.py llm_json 과 같음)
        fixed = json.JSONDecoder().raw_decode(res.output_text.strip())[0]["corrected"].strip()
    except Exception as e:
        log.warning("Luna 보정 실패, 서버 교정 문장을 씀: %r", e)
        return text_ko
    return fixed or text_ko
