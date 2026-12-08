# -*- coding: utf-8 -*-
"""HyDE (Hypothetical Document Embeddings).

질문을 그대로 임베딩하는 대신, 먼저 모델에게 질문에 대한 "가상의 답변 문단"을
쓰게 한 뒤 그 문단으로 검색한다. 질문("SRAM 소프트 오류 원인은?")보다 답변처럼
생긴 문장("Soft errors in SRAM are caused by alpha particles ...")이 문서의 청크와
더 비슷하게 생겼기 때문이다. 가상 답변의 내용이 틀려도 괜찮다. 검색에만 쓰고
최종 답변은 실제로 찾은 청크를 근거로 만든다.

  · 가상 답변은 영문으로 쓴다. 적재한 문서가 영문이라 질문이 한국어여도
    영문 문단이 청크와 더 가깝고, BM25의 단어도 겹친다.
  · 벡터 검색: 질문 벡터와 가상 답변 벡터의 평균으로 찾는다(HyDE 논문의 방식).
  · BM25 검색: 질문 뒤에 가상 답변을 이어 붙인 글로 찾는다.
"""

import math

from . import config, llm

# 출력 언어는 시스템 지시(instructions)로 고정한다. 질문 본문에만 적으면 한국어 질문에
# 모델이 한국어로 답하는 경우가 있었다.
INSTRUCTIONS = """You write hypothetical document passages used only for search retrieval.
Your output language is ALWAYS English. If the question is in Korean or any other language,
understand it, but write the passage in English only. Never output Korean (Hangul)."""

PROMPT = """Write a short English passage that answers the question below, as if it were an excerpt from an English technical document.
- 3 to 5 sentences. Use the specific technical terms such a document would use.
- Do not mention that you are unsure and do not refuse; write plausible content.
- Output only the passage, with no title or preface.

Question: {question}

English passage:"""

RETRY_NOTE = "\n\n(Your previous answer was not in English. Write the passage in English only.)"


def _hangul_ratio(text):
    letters = [c for c in text if c.isalpha()]
    return sum("가" <= c <= "힣" for c in letters) / len(letters) if letters else 0.0


def generate(question):
    """질문 → 영문 가상 답변 문단. 한글이 섞여 나오면 한 번 더 요청한다."""
    prompt = PROMPT.format(question=question)
    text = llm.generate(prompt, max_tokens=config.HYDE_MAX_TOKENS, instructions=INSTRUCTIONS)
    if _hangul_ratio(text) > 0.05:
        text = llm.generate(prompt + RETRY_NOTE, max_tokens=config.HYDE_MAX_TOKENS,
                            instructions=INSTRUCTIONS)
    return text


def combine(*vectors):
    """여러 벡터의 평균을 길이 1로 맞춘다."""
    mean = [sum(xs) / len(vectors) for xs in zip(*vectors)]
    norm = math.sqrt(sum(x * x for x in mean)) or 1.0
    return [x / norm for x in mean]
