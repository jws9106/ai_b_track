# -*- coding: utf-8 -*-
"""질문 → 근거 청크 (벡터 검색만 사용).

BM25·하이브리드·HyDE·재정렬 없이, 질문을 임베딩한 벡터와 코사인 유사도가
가장 높은 청크를 ChromaDB에서 찾아 돌려준다.

    from lab.retrieve import retrieve_evidence
    chunks = retrieve_evidence("SRAM에서 소프트 오류가 생기는 원인은?")
"""
from . import llm, store

DEFAULT_K = 3


def retrieve_evidence(question, k=DEFAULT_K):
    """질문 하나를 받아 벡터 검색으로 찾은 근거 청크 k개(기본 3개)를 돌려준다.

    반환: 유사도 높은 순 리스트. 각 항목은
      {rank, score(코사인 유사도), distance, text, document, chunk_index, page, strategy, n_chars}
    DB가 비어 있으면 빈 리스트, 청크가 k개보다 적으면 있는 만큼 돌려준다.
    키가 없거나 API 호출이 실패하면 llm.LLMError가 그대로 올라간다.
    """
    question = (question or "").strip()
    if not question:
        raise ValueError("질문이 비어 있습니다.")
    if k < 1:
        raise ValueError("k는 1 이상이어야 합니다.")
    vector = llm.embed_one(question)
    return store.query(vector, k)
