# -*- coding: utf-8 -*-
"""벡터 저장소 (ChromaDB).

저장 1건은 청크 원문, 벡터, 메타데이터(문서명·청크 번호·페이지·전략)로 이루어진다.
메타데이터는 검색 결과에 출처를 표시하는 데 쓴다.

임베딩은 앱에서 직접 계산해 넣는다. Chroma의 기본 임베딩 함수를 쓰지 않으므로
별도 모델을 내려받지 않는다.
"""

import hashlib
import json
import os
import shutil

import chromadb

from . import config


def _client():
    os.makedirs(config.STORE_DIR, exist_ok=True)
    return chromadb.PersistentClient(path=config.STORE_DIR)


def _collection(client=None):
    client = client or _client()
    return client.get_or_create_collection(
        name=config.COLLECTION,
        metadata={"hnsw:space": "cosine"},
    )


# 적재 내용이 바뀔 때마다 1씩 오른다. BM25 색인이 다시 만들지 판단하는 데 쓴다.
_VERSION = [0]


def version():
    return _VERSION[0]


def all_records():
    """적재된 청크 전체의 원문과 메타데이터. → (원문 목록, 메타데이터 목록)"""
    col = _collection()
    if col.count() == 0:
        return [], []
    got = col.get(include=["documents", "metadatas"])
    return got.get("documents") or [], got.get("metadatas") or []


def reset():
    """저장소를 비운다. 이후 적재는 빈 컬렉션에서 다시 시작한다."""
    try:
        _client().delete_collection(config.COLLECTION)
    except Exception:                          # noqa: BLE001 — 컬렉션이 없으면 무시한다
        pass
    _VERSION[0] += 1
    shutil.rmtree(config.PROFILE_DIR, ignore_errors=True)


# ── 의미 기반 청킹 기록 ──────────────────────────────────────────────
# 문장 유사도 배열은 청크 메타데이터에 넣기에 크므로 문서마다 JSON 파일로 따로 둔다.
# 파일명은 문서명의 해시라서 문서명에 어떤 글자가 있어도 폴더 밖을 가리키지 않는다.
def _profile_path(doc_name):
    digest = hashlib.sha1(doc_name.encode("utf-8")).hexdigest()
    return os.path.join(config.PROFILE_DIR, digest + ".json")


def save_profile(doc_name, profile):
    os.makedirs(config.PROFILE_DIR, exist_ok=True)
    with open(_profile_path(doc_name), "w", encoding="utf-8") as f:
        json.dump({**profile, "document": doc_name}, f, ensure_ascii=False)


def load_profile(doc_name):
    try:
        with open(_profile_path(doc_name), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def delete_profile(doc_name):
    try:
        os.remove(_profile_path(doc_name))
    except OSError:
        pass


def wipe_files():
    """파일까지 지운다. 앱을 초기 상태로 되돌릴 때만 쓴다."""
    shutil.rmtree(config.STORE_DIR, ignore_errors=True)


def add(doc_name, chunks, vectors):
    try:
        _add(doc_name, chunks, vectors)
    finally:
        _VERSION[0] += 1          # 바꾼 뒤에 올린다. 바뀌는 도중에 만든 색인은 버려진다


def _add(doc_name, chunks, vectors):
    col = _collection()
    col.add(
        ids=["%s#%d" % (doc_name, c["index"]) for c in chunks],
        documents=[c["text"] for c in chunks],
        embeddings=vectors,
        metadatas=[{
            "document": doc_name,
            "chunk_index": c["index"],
            "page": c["page"],
            "strategy": c["strategy"],
            "n_chars": c["n_chars"],
        } for c in chunks],
    )


def status():
    """적재 현황. 문서별 청크 수와 적용된 전략."""
    try:
        col = _collection()
        n = col.count()
    except Exception:                          # noqa: BLE001
        return {"total": 0, "documents": [], "database": "ChromaDB", "model": config.EMBED_MODEL, "dim": config.EMBED_DIM}
    if n == 0:
        return {"total": 0, "documents": [], "database": "ChromaDB", "model": config.EMBED_MODEL, "dim": config.EMBED_DIM}

    got = col.get(include=["metadatas"])
    by_doc = {}
    for m in got.get("metadatas") or []:
        d = by_doc.setdefault(m.get("document", "?"),
                              {"document": m.get("document", "?"),
                               "chunks": 0, "strategy": m.get("strategy", "?")})
        d["chunks"] += 1
    return {
        "total": n,
        "database": "ChromaDB",
        "documents": sorted(by_doc.values(), key=lambda x: x["document"]),
        "model": config.EMBED_MODEL,
        "dim": config.EMBED_DIM,
    }


def query(vector, k):
    col = _collection()
    if col.count() == 0:
        return []
    res = col.query(
        query_embeddings=[vector],
        n_results=min(k, col.count()),
        include=["documents", "metadatas", "distances"],
    )
    out = []
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for rank, (text, meta, dist) in enumerate(zip(docs, metas, dists), 1):
        out.append({
            "rank": rank,
            "score": round(1.0 - float(dist), 4),   # cosine 거리 → 유사도
            "distance": round(float(dist), 4),
            "text": text,
            **{k2: meta.get(k2) for k2 in
               ("document", "chunk_index", "page", "strategy", "n_chars")},
        })
    return out


def peek_vector(doc_name, chunk_index, head=10):
    """청크 하나의 벡터 앞부분을 돌려준다. 문장이 숫자 배열로 변환된 결과를 확인하는 데 쓴다."""
    col = _collection()
    got = col.get(ids=["%s#%d" % (doc_name, chunk_index)], include=["embeddings"])
    vecs = got.get("embeddings")
    if vecs is None or len(vecs) == 0:
        return None
    v = list(vecs[0])
    return {"dim": len(v), "head": [round(float(x), 4) for x in v[:head]]}


def document_records(doc_name, offset=0, limit=40):
    """DB에 저장된 청크 원문, 메타데이터와 벡터를 조회한다."""
    col = _collection()
    matched = col.get(where={"document": doc_name}, include=["metadatas"])
    pairs = sorted(zip(matched["ids"], matched["metadatas"]),
                   key=lambda pair: pair[1].get("chunk_index", 0))
    ids = [pair[0] for pair in pairs[offset:offset + limit]]
    records = []
    if ids:
        got = col.get(ids=ids, include=["documents", "metadatas", "embeddings"])
        for i, record_id in enumerate(got["ids"]):
            vector = got["embeddings"][i]
            records.append({"id": record_id, "text": got["documents"][i],
                            **got["metadatas"][i], "dim": len(vector),
                            "vector_head": [round(float(x), 4) for x in vector[:10]]})
        records.sort(key=lambda r: r["chunk_index"])
    return {"document": doc_name, "total": len(pairs), "records": records,
            "offset": offset, "next_offset": offset + len(records)}


def delete_document(doc_name):
    """지정한 문서의 청크, 벡터와 메타데이터를 삭제한다."""
    col = _collection()
    count = len(col.get(where={"document": doc_name}, include=[])["ids"])
    col.delete(where={"document": doc_name})
    _VERSION[0] += 1
    delete_profile(doc_name)
    return count
