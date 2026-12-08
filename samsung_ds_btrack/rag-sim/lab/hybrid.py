# -*- coding: utf-8 -*-
"""하이브리드 검색: 벡터 검색과 BM25 검색의 순위를 RRF로 합친다.

RRF(Reciprocal Rank Fusion)는 점수 대신 순위만 쓴다. 청크마다
    RRF = Σ 1 / (RRF_K + 순위)
를 더한다. 벡터 유사도(0~1)와 BM25 점수(상한 없음)는 단위가 달라 그대로 더할 수
없지만, 순위는 두 방식에서 같은 의미라 바로 합칠 수 있다. 두 방식 모두에서
위쪽에 오른 청크가 가장 높고, 한쪽에만 나온 청크도 순위만큼 점수를 받는다.
"""

from . import config


def _key(h):
    return (h.get("document"), h.get("chunk_index"))


def fuse(vector_hits, bm25_hits, k):
    """두 검색 결과 → RRF 순으로 다시 매긴 상위 k개."""
    merged = {}
    for source, hits in (("vector", vector_hits), ("bm25", bm25_hits)):
        for h in hits:
            m = merged.setdefault(_key(h), {
                **{f: h.get(f) for f in
                   ("text", "document", "chunk_index", "page", "strategy", "n_chars")},
                "rrf": 0.0, "vector_rank": None, "vector_score": None,
                "bm25_rank": None, "bm25_score": None, "matched": [],
            })
            m["rrf"] += 1.0 / (config.RRF_K + h["rank"])
            m[source + "_rank"] = h["rank"]
            m[source + "_score"] = h["score"]
            if source == "bm25":
                m["matched"] = h.get("matched") or []

    # 동점이면 벡터 순위가 높은 쪽을 앞에 둔다
    ordered = sorted(merged.values(), key=lambda m: (
        -m["rrf"], m["vector_rank"] or 10 ** 6, m["bm25_rank"] or 10 ** 6))
    out = []
    for rank, m in enumerate(ordered[:k], 1):
        rrf = m.pop("rrf")
        out.append({"rank": rank, "score": round(rrf, 4), "distance": None, **m})
    return out
