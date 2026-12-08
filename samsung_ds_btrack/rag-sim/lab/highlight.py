# -*- coding: utf-8 -*-
"""근거 청크 안에서 질문과 가장 가까운 문장을 찾는다.

검색으로 꺼낸 청크를 문장 단위로 자르고, 문장마다 임베딩해 질문 벡터와의
코사인 유사도를 잰다. 청크마다 가장 가까운 문장 하나를 화면에서 강조한다.

자른 조각을 순서대로 이어 붙이면 청크 원문과 글자 하나 다르지 않게 된다.
화면은 조각을 그대로 이어 그리고, 가장 가까운 조각만 <mark>로 감싼다.
"""

import math
import re

from . import llm

# 마침표·물음표·느낌표 뒤의 공백, 또는 빈 줄에서 자른다.
# "3.5"처럼 뒤에 공백이 없는 마침표에서는 자르지 않는다.
_SENT_END = re.compile(r"(?<=[.!?。？！])\s+|\n\s*\n")

# 이보다 짧은 조각("1." 같은 번호, 짧은 머리글)은 뒤 문장에 붙인다.
MIN_CHARS = 10


def split_sentences(text):
    """청크 원문 → 문장 조각 목록. ''.join(결과) == text."""
    parts, last = [], 0
    for m in _SENT_END.finditer(text):
        parts.append(text[last:m.end()])
        last = m.end()
    if last < len(text):
        parts.append(text[last:])

    merged, carry = [], ""
    for p in parts:
        carry += p
        if len(carry.strip()) >= MIN_CHARS:
            merged.append(carry)
            carry = ""
    if carry:
        if merged:
            merged[-1] += carry
        else:
            merged.append(carry)
    return merged


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def annotate(query_vec, hits):
    """hits 각각에 sentences([{text, score}])와 best(가장 가까운 문장 번호)를 붙인다.

    모든 청크의 문장을 한 번에 모아 임베딩한다(배치는 llm.embed_many가 나눈다).
    → 임베딩한 문장 수
    """
    per_hit = [split_sentences(h.get("text") or "") for h in hits]
    flat = [s for sents in per_hit for s in sents]
    if not flat:
        return 0
    vectors = llm.embed_many([s.strip() for s in flat])

    i = 0
    for h, sents in zip(hits, per_hit):
        scored = []
        for s in sents:
            scored.append({"text": s, "score": round(cosine(query_vec, vectors[i]), 4)})
            i += 1
        h["sentences"] = scored
        h["best"] = max(range(len(scored)), key=lambda j: scored[j]["score"]) if scored else None
    return len(flat)
