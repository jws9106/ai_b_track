# -*- coding: utf-8 -*-
"""재정렬: 검색 후보가 질문에 답할 근거인지 Decisions API로 판정하고 그 확률로 다시 줄 세운다.

벡터 검색은 "질문과 비슷하게 생긴" 청크를 찾는다. 목차·참고문헌처럼 단어는 겹치지만
답이 들어 있지 않은 청크도 위로 올라온다. 재정렬은 후보 하나하나를 질문과 함께
판정 모델에 보내 "이 청크로 질문에 답할 수 있는가"의 확률을 받고, 그 확률 순으로 바꾼다.

판정 실패(HTTP·네트워크 오류, 거부, 응답 형식 오류)는 확률 0으로 바꾸지 않는다.
실패한 후보는 실패 종류를 달아 맨 뒤에 원래 순서대로 두고, 답변 근거로 쓰지 않는다.
"""

import numbers
from concurrent.futures import ThreadPoolExecutor

from . import config, llm

QUESTION_NAME = "is_answer_evidence"

INSTRUCTIONS = (
    "제공된 문서 청크에 질문에 답하는 데 직접 쓸 수 있는 근거가 들어 있는가? "
    "질문과 주제만 비슷하거나 단어만 겹치고 답이 될 내용이 없으면 근거로 판단하지 않는다. "
    "목차나 참고문헌 목록처럼 제목만 나열된 부분은 근거로 판단하지 않는다. "
    "청크에 적힌 내용만 평가하고 외부 지식으로 보완하지 않는다. "
    "질문과 청크의 언어가 달라도 내용으로 판단한다."
)

STATUS_LABEL = {
    "ok": "완료", "http_error": "HTTP 오류", "network_error": "네트워크 오류",
    "refusal": "거부", "format_error": "응답 형식 오류", "no_key": "API 키 없음",
}


def build_input(question, hit):
    return "다음은 질문과, 검색으로 찾은 문서 청크 하나이다.\n질문: %s\n\n청크 (%s · %s쪽 · #%s):\n%s" % (
        question, hit.get("document", "?"), hit.get("page", "?"),
        hit.get("chunk_index", "?"), hit.get("text", ""))


def judge(question, hit):
    """→ {status, probability, error}. probability는 status가 ok일 때만 숫자다."""
    try:
        res = llm.decide(build_input(question, hit), [{
            "type": "predicate", "name": QUESTION_NAME, "instructions": INSTRUCTIONS}])
    except llm.LLMError as e:
        return {"status": e.kind if e.kind in STATUS_LABEL else "http_error",
                "probability": None, "error": str(e)}

    ans = next((a for a in (res.get("answers") or [])
                if isinstance(a, dict) and a.get("name") == QUESTION_NAME), None)
    if ans is None:
        return {"status": "format_error", "probability": None, "error": "판정 항목이 응답에 없습니다"}
    if ans.get("type") == "refusal":
        return {"status": "refusal", "probability": None, "error": "판정을 거부했습니다"}
    p = ans.get("probability")
    if isinstance(p, bool) or not isinstance(p, numbers.Real) or not 0 <= p <= 1:
        return {"status": "format_error", "probability": None, "error": "확률이 0~1 숫자가 아닙니다"}
    return {"status": "ok", "probability": float(p), "error": None}   # 반올림하지 않는다


def rerank(question, candidates):
    """후보(검색 순위 rank를 가진 청크 목록) → 판정 확률 순으로 다시 매긴 목록.

    각 항목에 before_rank(검색 순위), rank(재정렬 순위), change(올라간 칸 수),
    status, probability, error를 붙인다. 후보 목록 자체는 바꾸지 않는다.
    """
    with ThreadPoolExecutor(max_workers=config.RERANK_WORKERS) as ex:
        verdicts = list(ex.map(lambda h: judge(question, h), candidates))

    rows = [{**h, "before_rank": h["rank"], **v} for h, v in zip(candidates, verdicts)]
    ok = sorted((r for r in rows if r["status"] == "ok"),
                key=lambda r: (-r["probability"], r["before_rank"]))
    failed = [r for r in rows if r["status"] != "ok"]
    out = ok + failed
    for i, r in enumerate(out, 1):
        r["rank"] = i
        r["change"] = r["before_rank"] - i
    return out


def evidence(rows, threshold, k):
    """답변 근거로 쓸 청크: 판정에 성공했고 확률이 기준값 이상인 것 중 위에서 k개."""
    return [r for r in rows if r["status"] == "ok" and r["probability"] >= threshold][:k]
