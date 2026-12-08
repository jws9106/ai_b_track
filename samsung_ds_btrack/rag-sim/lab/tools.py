# -*- coding: utf-8 -*-
"""LLM이 호출할 수 있는 도구 정의 (OpenAI Responses API function tool 형식).

    from lab import tools
    payload = {"model": ..., "input": ..., "tools": tools.TOOLS}
    # 응답의 function_call 항목마다:
    output = tools.run_tool(item["name"], item["arguments"])
    # → {"type": "function_call_output", "call_id": item["call_id"], "output": output}
"""
import json

from . import llm
from .retrieve import retrieve_evidence

SEMICONDUCTOR_SEARCH_TOOL = {
    "type": "function",
    "name": "search_semiconductor_docs",
    "description": (
        "적재된 반도체 기술 문서(메모리 소자, SRAM·DRAM, 소프트 오류·방사선 영향, "
        "공정·신뢰성 등)에서 질문과 의미가 가장 가까운 근거 청크 3개를 벡터 검색으로 찾는다. "
        "반도체 관련 사실·원리·수치를 답하기 전에 호출하고, 반환된 청크의 내용과 "
        "출처(문서명·쪽)를 근거로 답한다. 결과가 비어 있으면 문서에 근거가 없다는 뜻이다."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "찾을 반도체 관련 질문이나 핵심어. 예: 'SRAM 소프트 오류의 원인'",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}

TOOLS = [SEMICONDUCTOR_SEARCH_TOOL]


def search_semiconductor_docs(query):
    """도구 본체: 근거 청크 3개를 LLM이 읽기 좋은 형태로 줄여 돌려준다."""
    hits = retrieve_evidence(query, k=3)
    return {
        "query": query,
        "results": [
            {
                "rank": h["rank"],
                "score": h["score"],
                "document": h["document"],
                "page": h["page"],
                "chunk_index": h["chunk_index"],
                "text": h["text"],
            }
            for h in hits
        ],
    }


_HANDLERS = {"search_semiconductor_docs": search_semiconductor_docs}


def run_tool(name, arguments):
    """function_call 하나를 실행하고 function_call_output에 넣을 JSON 문자열을 돌려준다.

    arguments는 모델이 보낸 JSON 문자열(또는 dict). 실패해도 예외를 올리지 않고
    {"error", "kind"}로 돌려줘서, 모델이 빈 결과와 실패를 구분할 수 있게 한다.
    """
    try:
        handler = _HANDLERS.get(name)
        if handler is None:
            raise KeyError(name)
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        result = handler(**args)
    except KeyError:
        result = {"error": "알 수 없는 도구: %s" % name, "kind": "unknown_tool"}
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        result = {"error": "잘못된 인자: %s" % e, "kind": "bad_arguments"}
    except llm.LLMError as e:
        result = {"error": str(e), "kind": e.kind}
    return json.dumps(result, ensure_ascii=False)
