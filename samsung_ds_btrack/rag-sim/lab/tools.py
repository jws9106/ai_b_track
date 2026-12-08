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
        "반도체 품질·신뢰성 영문 기술 문서 4종에서 질문과 의미가 가장 가까운 근거 청크 3개를 "
        "찾는다. 수록 문서:\n"
        "1) Samsung DS Quality Handbook (Rev.05, 2021; DS=Device Solutions, 즉 삼성반도체): 품질 방침, 품질경영시스템(QMS)·감사, "
        "제품 개발·인증(qualification) 단계, 소프트웨어 품질, 원자재·외주 품질, 제조 품질 "
        "(공정 변경 관리, 계측 장비 관리, 부적합품 처리, 추적성), 고객 품질 지원.\n"
        "2) ST AN4750 'Handling of soft errors in STM32 applications': 고장 분류(체계적·랜덤), "
        "IEC 61508(SIL)·IEC 60730 Class B 기능 안전, 검출·보상 기법, 구조적·기능적·시간적·정보 "
        "중복(redundancy), SRAM 소프트 오류 대응 하드웨어(ECC·패리티)·소프트웨어 기법.\n"
        "3) TI SLZA002 '플랜지 실장 패키지의 습기 민감도(MSL) 분류': IPC/J-STD-020 MSL 시험, "
        "노출 다이 패들 패키지, 무연 리플로 시 박리(delamination)와 완화 기법, 경쟁사 비교.\n"
        "4) Baumann 'Soft-Error Mitigation' (IEEE 2005): 소프트 오류의 세 가지 원인(패키지 "
        "우라늄·토륨의 알파 입자, 고에너지 우주선 중성자, BPSG의 붕소-10과 저에너지 중성자), "
        "전하 수집(Qcoll)·임계 전하, SER(FIT) 단위, 공정 미세화에 따른 DRAM·SRAM·플립플롭·조합 "
        "논리의 SER 추세, 재료 정제·BPSG 제거·ECC 등 완화 방법.\n"
        "반도체 품질 관리, 신뢰성 시험, 패키지 습기 민감도, 소프트 오류의 원인·영향·대책을 "
        "답하기 전에 호출한다. 문서가 영어이므로 영문 핵심어(soft error, alpha particle, MSL, "
        "delamination 등)를 함께 넣으면 더 잘 찾는다. 청크 내용과 출처(문서명·쪽)를 근거로 "
        "답하고, 결과가 관련 없거나 비어 있으면 문서에 근거가 없다고 답한다."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "찾을 반도체 관련 질문이나 핵심어. 영문 용어를 섞으면 정확도가 오른다. "
                    "예: 'SRAM 소프트 오류 원인 alpha particle neutron', "
                    "'MSL 시험 후 delamination 완화 방법', '공정 변경 관리 process change notification'"
                ),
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
