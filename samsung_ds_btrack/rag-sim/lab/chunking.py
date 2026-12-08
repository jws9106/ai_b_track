# -*- coding: utf-8 -*-
"""문서를 조각으로 자르는 세 가지 방식. 오버랩 없이 자른다.

  fixed      길이만 기준으로 자른다. 문서 구조를 고려하지 않는다.
  structure  절 번호나 제목 줄을 경계로 삼는다. 구획이 뚜렷한 문서에 적합하다.
  paragraph  빈 줄로 나뉜 문단을 최소 단위로 삼는다. 문단 중간을 자르지 않는다.
  semantic   이웃 문장의 임베딩 유사도가 크게 떨어지는 곳에서 자른다. 임베딩 API를 호출한다.
"""

import re

from . import config, highlight, llm, parsing

# "2.2.1", "제10조", "Section 4", "4.1 Title" 같은 구획 시작 줄
_HEADING = re.compile(
    r"^\s*("
    r"\d+(\.\d+)+\.?\s+\S"                 # 2.2.1 제목
    r"|제\s*\d+\s*조"                       # 제10조
    r"|(Section|Chapter|Appendix)\s+\S"     # Section 4
    r"|\d+\.\s+[A-Z가-힣]"                  # 4. Title
    r")",
    re.IGNORECASE,
)


def _mk(text, start, pages, index, strategy):
    text = text.strip()
    return {
        "index": index,
        "text": text,
        "n_chars": len(text),
        "page": parsing.page_of(pages, start),
        "strategy": strategy,
    }


def _split_long(text, start, size):
    """상한을 넘는 덩어리를 길이 기준으로 다시 나눈다. (조각, 시작 위치) 목록을 돌려준다.

    마지막 조각이 너무 짧으면 앞 조각에 붙인다. `tations.`처럼 단어 중간이
    잘린 8자짜리 조각을 만들지 않기 위해서다.
    """
    out = []
    for i in range(0, len(text), size):
        out.append((text[i:i + size], start + i))
    if len(out) > 1 and len(out[-1][0].strip()) < size * 0.2:
        tail = out.pop()
        prev, prev_start = out[-1]
        out[-1] = (prev + tail[0], prev_start)
    return out


def _merge_short(blocks, size, floor_ratio=0.4):
    """연속된 짧은 덩어리를 상한까지 묶는다.

    구조 경계 전략은 목차 페이지에서 조각이 지나치게 잘게 나뉜다. `7.7. USB` 같은
    항목이 한 줄씩 끊겨 8~10자짜리 조각이 수백 개 생기므로 이웃 덩어리끼리 묶는다.
    """
    floor = size * floor_ratio
    out = []
    for body, start in blocks:
        if out and len(body.strip()) < floor and len(out[-1][0]) + len(body) + 1 <= size:
            prev, prev_start = out[-1]
            out[-1] = (prev + "\n" + body, prev_start)
        else:
            out.append((body, start))
    return out


def chunk_fixed(doc, size):
    pages, text = doc["pages"], doc["text"]
    out = []
    for i in range(0, len(text), size):
        piece = text[i:i + size]
        if piece.strip():
            out.append(_mk(piece, i, pages, len(out), "fixed"))
    return out


def chunk_structure(doc, size):
    pages, text = doc["pages"], doc["text"]
    lines = text.split("\n")

    # 제목 줄에서 끊어 덩어리를 만든다
    blocks, cur, cur_start, pos = [], [], 0, 0
    for ln in lines:
        if _HEADING.match(ln) and cur:
            blocks.append(("\n".join(cur), cur_start))
            cur, cur_start = [], pos
        cur.append(ln)
        pos += len(ln) + 1
    if cur:
        blocks.append(("\n".join(cur), cur_start))

    blocks = _merge_short(blocks, size)

    out = []
    for body, start in blocks:
        if not body.strip():
            continue
        for piece, off in (_split_long(body, start, size) if len(body) > size
                           else [(body, start)]):
            if piece.strip():
                out.append(_mk(piece, off, pages, len(out), "structure"))
    return out


def chunk_paragraph(doc, size):
    pages, text = doc["pages"], doc["text"]

    # 빈 줄로 문단을 나누되 시작 위치를 함께 들고 간다
    paras, pos = [], 0
    for part in re.split(r"\n\s*\n", text):
        paras.append((part, pos))
        pos += len(part) + 2

    out, buf, buf_start = [], "", None
    for body, start in paras:
        if not body.strip():
            continue
        if len(body) > size:                          # 문단 하나가 상한을 넘으면
            if buf:
                out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
                buf, buf_start = "", None
            for piece, off in _split_long(body, start, size):
                if piece.strip():
                    out.append(_mk(piece, off, pages, len(out), "paragraph"))
            continue
        if buf and len(buf) + len(body) + 2 > size:   # 더 담으면 넘친다
            out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
            buf, buf_start = "", None
        if not buf:
            buf, buf_start = body, start
        else:
            buf += "\n\n" + body
    if buf:
        out.append(_mk(buf, buf_start, pages, len(out), "paragraph"))
    return out


def _percentile(values, p):
    """선형 보간 백분위수. p=20이면 하위 20% 지점."""
    s = sorted(values)
    k = (len(s) - 1) * p / 100.0
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def chunk_semantic(doc, size, on_progress=None):
    """의미 기반. 이웃 문장끼리 유사도가 크게 떨어지는 곳에서 자른다. → (청크, 기록)

    1. 문서 전체를 문장으로 자르고 문장마다 임베딩한다.
    2. 문장 i와 i+1의 코사인 유사도를 차례로 잰다.
    3. 유사도가 전체의 하위 SEMANTIC_PERCENTILE% 지점보다 낮은 곳을 경계로 삼는다.
    길이 상한(size)은 그대로 지킨다. 문장을 더 담으면 상한을 넘을 때도 끊고,
    이 경계는 "size"로 따로 표시한다. 상한보다 긴 문장 하나는 길이 기준으로 다시 나눈다.

    기록에는 임베딩 화면의 그래프가 쓰는 유사도·임계값·경계 위치가 담긴다.
    """
    pages, text = doc["pages"], doc["text"]
    if not text.strip():
        return [], None
    sents = highlight.split_sentences(text)
    vecs = llm.embed_many(
        [s.strip()[:config.SEMANTIC_EMBED_CHARS] or " " for s in sents], on_progress)
    sims = [highlight.cosine(vecs[i], vecs[i + 1]) for i in range(len(sents) - 1)]
    threshold = _percentile(sims, config.SEMANTIC_PERCENTILE) if sims else None

    out, breaks, chunk_of = [], [], []
    buf, buf_start, pos, force = "", 0, 0, False

    def flush():
        if buf.strip():
            out.append(_mk(buf, buf_start, pages, len(out), "semantic"))

    for i, s in enumerate(sents):
        if i > 0:
            kind = ("semantic" if sims[i - 1] < threshold else
                    "size" if force or len(buf) + len(s) > size else None)
            if kind:
                flush()
                buf = ""
                breaks.append({"after": i - 1, "kind": kind})
        force = False
        chunk_of.append(len(out))
        if len(s) > size:                      # 문장 하나가 상한을 넘으면 길이로 나눈다
            for piece, off in _split_long(s, pos, size):
                if piece.strip():
                    out.append(_mk(piece, off, pages, len(out), "semantic"))
            force = True
        else:
            if not buf:
                buf_start = pos
            buf += s
        pos += len(s)
    flush()

    profile = {
        "percentile": config.SEMANTIC_PERCENTILE,
        "threshold": round(threshold, 4) if threshold is not None else None,
        "size": size,
        "n_sentences": len(sents),
        "sims": [round(x, 4) for x in sims],
        "breaks": breaks,
        "chunk_of": chunk_of,
        "snippets": [" ".join(s.split())[:90] for s in sents],
    }
    return out, profile


_FN = {"fixed": chunk_fixed, "structure": chunk_structure, "paragraph": chunk_paragraph}


def chunk_with_profile(doc, strategy, size=None, on_progress=None):
    """→ (청크, 기록). 기록은 의미 기반 전략에만 있고 나머지는 None."""
    if strategy not in _FN and strategy != "semantic":
        raise ValueError("지원하지 않는 전략: %s" % strategy)
    size = int(size or config.CHUNK_SIZE_DEFAULT)
    size = max(config.CHUNK_SIZE_MIN, min(config.CHUNK_SIZE_MAX, size))
    if strategy == "semantic":
        chunks, profile = chunk_semantic(doc, size, on_progress)
    else:
        chunks, profile = _FN[strategy](doc, size), None
    for i, c in enumerate(chunks):             # 번호를 다시 매긴다
        c["index"] = i
    return chunks, profile


def chunk(doc, strategy, size=None):
    return chunk_with_profile(doc, strategy, size)[0]


def summarize(chunks):
    if not chunks:
        return {"count": 0, "min": 0, "max": 0, "avg": 0}
    sizes = [c["n_chars"] for c in chunks]
    return {
        "count": len(chunks),
        "min": min(sizes),
        "max": max(sizes),
        "avg": round(sum(sizes) / len(sizes)),
    }
