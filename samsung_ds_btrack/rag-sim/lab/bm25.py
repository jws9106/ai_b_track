# -*- coding: utf-8 -*-
"""BM25 키워드 검색.

임베딩 없이 단어가 얼마나 겹치는지로 점수를 매긴다. 질문의 단어가
  · 청크에 자주 나올수록(tf, k1로 포화)
  · 전체 청크 중 드물게 나오는 단어일수록(idf)
  · 청크가 평균보다 짧을수록(b로 길이 보정)
점수가 높다. 검색 대상은 ChromaDB에 적재된 청크 원문 전체다.

토큰: 영문·숫자는 소문자 단어 단위, 한글은 글자 2개씩 겹쳐 자른다(바이그램).
한글은 "오류는"·"오류를"처럼 조사가 붙으므로 단어 그대로는 잘 맞지 않는다.
형태소 분석기 없이도 "오류"가 겹치게 하려는 방식이다.
"""

import heapq
import math
import re
from collections import Counter

from . import config, store

_WORD = re.compile(r"[0-9a-zÀ-ɏ]+|[가-힣]+")

# 적재 내용이 바뀔 때만 색인을 다시 만든다(store.version()으로 판단)
_CACHE = {"version": None, "index": None}


def tokenize(text):
    out = []
    for w in _WORD.findall((text or "").lower()):
        if "가" <= w[0] <= "힣" and len(w) > 1:
            out += [w[i:i + 2] for i in range(len(w) - 1)]
        else:
            out.append(w)
    return out


def _index():
    version = store.version()
    if _CACHE["version"] == version and _CACHE["index"] is not None:
        return _CACHE["index"]
    docs, metas = store.all_records()
    tfs = [Counter(tokenize(d)) for d in docs]
    lens = [sum(tf.values()) for tf in tfs]
    n = len(docs)
    df = Counter()
    for tf in tfs:
        df.update(tf.keys())
    index = {
        "docs": docs, "metas": metas, "tfs": tfs, "lens": lens,
        "avgdl": (sum(lens) / n) if n else 0.0,
        # BM25+ 계열에서 흔히 쓰는 idf. 모든 청크에 나오는 단어도 음수가 되지 않는다
        "idf": {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()},
    }
    _CACHE.update(version=version, index=index)
    return index


def search(query, k):
    """→ (hits, 질문 토큰). 질문 단어가 하나도 겹치지 않는 청크는 돌려주지 않는다."""
    ix = _index()
    terms = list(dict.fromkeys(tokenize(query)))       # 순서를 지킨 중복 제거
    k1, b, avgdl = config.BM25_K1, config.BM25_B, ix["avgdl"] or 1.0

    scored = []
    for i, (tf, dl) in enumerate(zip(ix["tfs"], ix["lens"])):
        s, matched = 0.0, []
        for t in terms:
            f = tf.get(t)
            if f:
                s += ix["idf"][t] * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / avgdl))
                matched.append(t)
        if s > 0:
            scored.append((s, i, matched))

    hits = []
    for rank, (s, i, matched) in enumerate(heapq.nlargest(k, scored), 1):
        meta = ix["metas"][i] or {}
        hits.append({
            "rank": rank,
            "score": round(s, 4),
            "distance": None,
            "text": ix["docs"][i],
            "matched": matched,
            **{k2: meta.get(k2) for k2 in
               ("document", "chunk_index", "page", "strategy", "n_chars")},
        })
    return hits, terms
