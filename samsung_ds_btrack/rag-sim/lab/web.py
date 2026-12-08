# -*- coding: utf-8 -*-
"""로컬 웹서버와 API.

화면은 네 구획이고, 각 구획이 앞 구획의 산출물을 받는다.
  ① 문서   → ② 청킹 → ③ 임베딩·적재 → ④ 검색 테스트
"""

import json
import os
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import answer as answer_mod
from . import bm25, chunking, config, highlight, hybrid, hyde, llm, parsing, rerank, store

# 파싱 결과와 청킹 결과는 서버 메모리에 보관한다. 서버를 종료하면 사라진다.
# 적재한 데이터만 chroma_db에 남는다.
# profile은 의미 기반 청킹의 문장 유사도 기록이다. 적재할 때 문서와 함께 파일로 남긴다.
STATE = {"doc": None, "name": None, "chunks": [], "strategy": None, "size": None,
         "profile": None}

# 재정렬 결과: rerank_id → {질문, 재정렬 전 후보, 재정렬 후 목록}. 최근 RERANK_KEEP개만 둔다.
RERANKS = {}
RERANK_KEEP = 20
_RERANK_LOCK = threading.Lock()


def _read_upload(headers, rfile):
    """multipart/form-data에서 파일 하나를 꺼낸다. → (파일명, 바이트)

    표준 라이브러리의 cgi 모듈은 Python 3.13에서 제거되었다. PC마다
    Python 버전이 다를 수 있어 직접 파싱한다.
    """
    ctype = headers.get("Content-Type") or ""
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    if not m:
        return None, None
    boundary = ("--" + m.group(1)).encode()
    raw = rfile.read(int(headers.get("Content-Length") or 0))

    for part in raw.split(boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        head_s = head.decode("utf-8", "replace")
        if "filename=" not in head_s:
            continue
        fn = re.search(r'filename="([^"]*)"', head_s)
        if not fn or not fn.group(1):
            continue
        return fn.group(1), data.rstrip(b"\r\n-")
    return None, None


def _json(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "rag-lab"

    def log_message(self, fmt, *args):
        print("  %s" % (fmt % args))

    # ── 정적 파일 ───────────────────────────────────────────────────
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            path = "/index.html"
        if path == "/api/status":
            return self._api_status()
        if path == "/api/document":
            return self._api_document()
        if path == "/api/chunks":
            return self._api_chunks()

        fs = os.path.join(config.STATIC_DIR, path.lstrip("/"))
        if not os.path.isfile(fs):
            return _json(self, {"error": "not found"}, 404)
        ctype = ("text/html" if fs.endswith(".html") else
                 "text/css" if fs.endswith(".css") else
                 "application/javascript" if fs.endswith(".js") else
                 "application/octet-stream")
        with open(fs, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "%s; charset=utf-8" % ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/document/reset":
                STATE.update(doc=None, name=None, chunks=[], strategy=None, size=None, profile=None)
                return _json(self, {"ok": True})
            if path == "/api/upload":
                return self._api_upload()
            if path == "/api/chunk":
                return self._api_chunk()
            if path == "/api/embed":
                return self._api_embed()
            if path == "/api/search":
                return self._api_search()
            if path == "/api/rerank":
                return self._api_rerank()
            if path == "/api/rerank/answer":
                return self._api_rerank_answer()
            if path in ("/api/store/document", "/api/store/delete-document"):
                body = self._body()
                name = body.get("document")
                if not isinstance(name, str) or not name.strip():
                    return _json(self, {"error": "문서명을 지정하세요"}, 400)
                if path == "/api/store/document":
                    offset = max(0, int(body.get("offset", 0)))
                    got = store.document_records(name, offset)
                    if offset == 0:                # 첫 쪽에만 그래프용 기록을 싣는다
                        got["profile"] = store.load_profile(name)
                    return _json(self, got)
                deleted = store.delete_document(name)
                RERANKS.clear()                    # 지운 청크로 답변을 다시 만들지 않게 한다
                return _json(self, {"deleted": deleted, "status": store.status()})
            if path == "/api/vector":
                return self._api_vector()
            if path == "/api/reset":
                store.reset()
                RERANKS.clear()
                return _json(self, {"ok": True, "status": store.status()})
            return _json(self, {"error": "not found"}, 404)
        except Exception as e:                 # noqa: BLE001
            traceback.print_exc()
            return _json(self, {"error": str(e)}, 500)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    # ── ① 문서 ─────────────────────────────────────────────────────
    def _api_upload(self):
        filename, data = _read_upload(self.headers, self.rfile)
        if not filename or not data:
            return _json(self, {"error": "파일이 없습니다"}, 400)

        os.makedirs(config.DATA_DIR, exist_ok=True)
        name = os.path.basename(filename)
        dest = os.path.join(config.DATA_DIR, name)
        with open(dest, "wb") as f:
            f.write(data)

        STATE.update(doc=None, name=None, chunks=[], strategy=None, size=None, profile=None)
        print("파싱 시작 — %s" % name)
        doc = parsing.parse_pdf(dest)
        STATE.update({"doc": doc, "name": name, "chunks": [],
                      "strategy": None, "size": None, "profile": None})
        print("파싱 완료 — %d쪽 / %d자 / 글자가 거의 없는 페이지 %d쪽"
              % (doc["n_pages"], doc["n_chars"], len(doc["thin_pages"])))
        return _json(self, self._doc_payload())

    def _doc_payload(self):
        doc = STATE["doc"]
        if not doc:
            return {"loaded": False}
        return {
            "loaded": True,
            "name": STATE["name"],
            "n_pages": doc["n_pages"],
            "n_chars": doc["n_chars"],
            "thin_pages": doc["thin_pages"],
            "empty_pages": doc["empty_pages"],
            "pages": [{"page": p["page"], "n_chars": p["n_chars"],
                       "thin": parsing.is_thin(p)} for p in doc["pages"]],
        }

    def _api_document(self):
        q = self.path.split("?", 1)
        page = 1
        if len(q) > 1:
            for kv in q[1].split("&"):
                if kv.startswith("page="):
                    page = int(kv[5:] or 1)
        doc = STATE["doc"]
        if not doc:
            return _json(self, {"loaded": False})
        page = max(1, min(page, doc["n_pages"]))
        p = doc["pages"][page - 1]
        return _json(self, {"loaded": True, "page": page,
                            "n_pages": doc["n_pages"],
                            "n_chars": p["n_chars"],
                            "thin": parsing.is_thin(p),
                            "text": p["text"]})

    # ── ② 청킹 ─────────────────────────────────────────────────────
    def _api_chunk(self):
        if not STATE["doc"]:
            return _json(self, {"error": "먼저 PDF를 올려 주세요"}, 400)
        body = self._body()
        strategy = body.get("strategy", "fixed")
        size = body.get("size", config.CHUNK_SIZE_DEFAULT)
        if strategy not in config.STRATEGIES:
            return _json(self, {"error": "지원하지 않는 전략입니다"}, 400)

        def progress(done, total):
            print("  문장 임베딩 %d/%d" % (done, total))

        chunks, profile = chunking.chunk_with_profile(STATE["doc"], strategy, size, progress)
        STATE.update({"chunks": chunks, "strategy": strategy, "size": size,
                      "profile": profile})
        print("청킹 — %s / %d자 기준 / 청크 %d개"
              % (config.STRATEGIES[strategy], size, len(chunks)))
        if profile:
            n_sem = sum(1 for b in profile["breaks"] if b["kind"] == "semantic")
            print("   의미 경계 — 문장 %d개 / 하위 %d%% 임계값 %s / 의미 경계 %d · 길이 경계 %d"
                  % (profile["n_sentences"], profile["percentile"], profile["threshold"],
                     n_sem, len(profile["breaks"]) - n_sem))
        return _json(self, {"strategy": strategy,
                            "strategy_label": config.STRATEGIES[strategy],
                            "size": size,
                            "summary": chunking.summarize(chunks),
                            "chunks": chunks})

    def _api_chunks(self):
        return _json(self, {"chunks": STATE["chunks"],
                            "strategy": STATE["strategy"],
                            "summary": chunking.summarize(STATE["chunks"])})

    # ── ③ 임베딩 · 적재 ────────────────────────────────────────────
    def _api_embed(self):
        if not STATE["chunks"]:
            return _json(self, {"error": "먼저 청킹을 실행하세요"}, 400)
        chunks = STATE["chunks"]
        print("임베딩 시작 — %d개" % len(chunks))

        def progress(done, total):
            print("  임베딩 %d/%d" % (done, total))

        vectors = llm.embed_many([c["text"] for c in chunks], progress)
        # 같은 문서를 다시 적재하면 이전 기록을 먼저 지운다. Chroma의 add는 이미 있는
        # id를 조용히 건너뛰므로, 지우지 않으면 이전 전략의 청크가 섞여 남는다.
        store.delete_document(STATE["name"])
        store.add(STATE["name"], chunks, vectors)
        if STATE["profile"]:
            store.save_profile(STATE["name"], STATE["profile"])
        print("적재 완료 — %s / %d건" % (STATE["name"], len(chunks)))
        return _json(self, {"ok": True, "added": len(chunks),
                            "status": store.status()})

    def _api_status(self):
        # 새로고침해도 지금까지 진행한 단계가 화면에 그대로 복원되어야 한다
        return _json(self, {"store": store.status(),
                            "document": self._doc_payload(),
                            "chunking": {"strategy": STATE["strategy"],
                                         "label": config.STRATEGIES.get(STATE["strategy"]),
                                         "size": STATE["size"],
                                         "summary": chunking.summarize(STATE["chunks"])},
                            "strategies": config.STRATEGIES,
                            "defaults": {"size": config.CHUNK_SIZE_DEFAULT,
                                         "k": config.TOP_K_DEFAULT}})

    def _api_vector(self):
        body = self._body()
        got = store.peek_vector(body.get("document"), int(body.get("chunk_index", 0)))
        return _json(self, got or {"error": "적재되지 않은 청크입니다"})

    # ── ④ 검색 ─────────────────────────────────────────────────────
    def _api_search(self):
        body = self._body()
        q = (body.get("query") or "").strip()
        k = max(1, min(int(body.get("k", config.TOP_K_DEFAULT)), config.TOP_K_MAX))
        if not q:
            return _json(self, {"error": "질문을 입력하세요"}, 400)
        mode = body.get("mode") or "hybrid"
        if mode not in ("hybrid", "vector", "bm25"):
            return _json(self, {"error": "지원하지 않는 검색 방식입니다"}, 400)

        out = {"query": q, "k": k, "mode": mode, "hyde": None}
        # 키워드 검색(bm25)은 임베딩을 쓰지 않는다. 문장 하이라이트를 켰을 때만 질문을 임베딩한다.
        need_vec = mode != "bm25" or bool(body.get("highlight"))
        vec = None            # 질문 벡터. 문장 하이라이트에 쓴다
        search_vec = None     # 벡터 검색에 쓰는 벡터. HyDE를 켜면 질문+가상 답변의 평균
        bm25_query = q        # BM25에 쓰는 글. HyDE를 켜면 질문 뒤에 가상 답변을 붙인다

        if body.get("hyde"):
            t0 = time.time()
            doc = hyde.generate(q)
            out["hyde"] = {"text": doc, "model": config.GEN_MODEL,
                           "latency": round(time.time() - t0, 2)}
            print("   HyDE 가상 답변 — %d자 / %.2f초" % (len(doc), out["hyde"]["latency"]))
            bm25_query = q + "\n" + doc
            if need_vec:
                vec, doc_vec = llm.embed_many([q, doc])
                search_vec = hyde.combine(vec, doc_vec)
        elif need_vec:
            vec = search_vec = llm.embed_one(q)
        if mode == "bm25":
            search_vec = None

        if mode == "hybrid":
            # 두 방식에서 후보를 넉넉히 꺼낸 뒤 순위를 RRF로 합친다
            n = max(k, config.HYBRID_CANDIDATES)
            vector_hits = store.query(search_vec, n)
            bm25_hits, terms = bm25.search(bm25_query, n)
            hits = hybrid.fuse(vector_hits, bm25_hits, k)
            out.update(query_tokens=terms, candidates=n, rrf_k=config.RRF_K)
        elif mode == "bm25":
            hits, terms = bm25.search(bm25_query, k)
            out["query_tokens"] = terms
        else:
            hits = store.query(search_vec, k)
        if search_vec is not None:
            out.update(query_vector_head=[round(float(x), 4) for x in search_vec[:10]],
                       dim=len(search_vec))
        out["hits"] = hits
        print("검색(%s) — %r → 1위 %s"
              % (mode, q[:40], hits[0]["chunk_index"] if hits else "없음"))

        # 근거 청크마다 질문과 가장 가까운 문장을 찾는다. 실패해도 검색 결과는 그대로 돌려준다.
        if body.get("highlight") and hits and vec is not None:
            try:
                t0 = time.time()
                n = highlight.annotate(vec, hits)
                print("   문장 하이라이트 — 문장 %d개 임베딩 / %.2f초" % (n, time.time() - t0))
            except llm.LLMError as e:
                out["highlight_error"] = str(e)
                print("   문장 하이라이트 실패 — %s" % e)

        # 답변 생성은 선택 사항이다. 검색 결과를 먼저 확인한 뒤 켤 수 있다.
        if body.get("answer"):
            t0 = time.time()
            got = answer_mod.answer(q, hits)
            out["answer"] = {**got, "latency": round(time.time() - t0, 2),
                             "model": config.GEN_MODEL}
            print("   답변 생성 — %d자 프롬프트 / %.2f초"
                  % (got["prompt_chars"], out["answer"]["latency"]))
        return _json(self, out)


    # ── ⑤ 재정렬 ───────────────────────────────────────────────────
    @staticmethod
    def _rerank_params(body):
        """후보 수·답변 근거 수·기준값을 범위 안으로 맞춘다. 숫자가 아니면 ValueError."""
        n = int(body.get("candidates", config.RERANK_CANDIDATES_DEFAULT))
        k = int(body.get("k", config.TOP_K_DEFAULT))
        threshold = float(body.get("threshold", config.RERANK_THRESHOLD_DEFAULT))
        return (max(1, min(n, config.RERANK_CANDIDATES_MAX)),
                max(1, min(k, config.TOP_K_MAX)),
                max(0.0, min(threshold, 1.0)))

    def _api_rerank(self):
        body = self._body()
        q = (body.get("query") or "").strip()
        if not q:
            return _json(self, {"error": "질문을 입력하세요"}, 400)
        try:
            n, k, threshold = self._rerank_params(body)
        except (TypeError, ValueError):
            return _json(self, {"error": "후보 수·근거 수·기준값은 숫자로 입력하세요"}, 400)

        # 재정렬 전: 벡터 검색 상위 n개. 재정렬 후 목록도 정확히 이 후보만 다시 줄 세운다.
        vec = llm.embed_one(q)
        before = store.query(vec, n)
        if not before:
            return _json(self, {"error": "데이터베이스가 비어 있습니다. ③에서 먼저 적재하세요."}, 400)
        t0 = time.time()
        after = rerank.rerank(q, before)
        latency = round(time.time() - t0, 2)
        failed = sum(1 for r in after if r["status"] != "ok")
        print("재정렬 — %r / 후보 %d개 / 판정 %.2f초 / 실패 %d건" % (q[:40], len(before), latency, failed))

        # 기준값을 바꿔 답변만 다시 만들 때 같은 후보를 쓰도록 id를 붙여 남겨 둔다.
        # 화면(탭)이 여러 개여도 서로의 후보를 덮어쓰지 않게 최근 몇 개를 따로 보관한다.
        rerank_id = uuid.uuid4().hex[:12]
        with _RERANK_LOCK:
            RERANKS[rerank_id] = {"query": q, "before": before, "after": after}
            while len(RERANKS) > RERANK_KEEP:
                RERANKS.pop(next(iter(RERANKS)))
        out = {"rerank_id": rerank_id, "query": q, "candidates": len(before), "k": k,
               "threshold": threshold,
               "model": config.DECISIONS_MODEL, "question": rerank.INSTRUCTIONS,
               "latency": latency, "failed": failed,
               "status_labels": rerank.STATUS_LABEL, "before": before, "after": after}
        if body.get("answer"):
            out["answers"] = self._rerank_answers(RERANKS[rerank_id], threshold, k)
        return _json(self, out)

    def _api_rerank_answer(self):
        body = self._body()
        st = RERANKS.get(body.get("rerank_id") or "")
        if not st:
            return _json(self, {"error": "재정렬 결과가 서버에 없습니다(서버 재시작·DB 변경). "
                                         "재정렬을 다시 실행하세요."}, 409)
        try:
            _, k, threshold = self._rerank_params(body)
        except (TypeError, ValueError):
            return _json(self, {"error": "근거 수·기준값은 숫자로 입력하세요"}, 400)
        return _json(self, {"query": st["query"], "threshold": threshold, "k": k,
                            "answers": self._rerank_answers(st, threshold, k)})

    @staticmethod
    def _rerank_answers(st, threshold, k):
        """같은 후보로 재정렬 전(벡터 상위 k)과 후(기준값 이상 상위 k)의 답변을 함께 만든다.

        재정렬 후 근거가 하나도 없으면 생성 모델을 부르지 않고 그 사실만 돌려준다.
        """
        q = st["query"]
        before_hits = st["before"][:k]
        after_hits = rerank.evidence(st["after"], threshold, k)

        def run(hits):
            if not hits:
                return {"no_evidence": True, "used": [],
                        "text": "기준값 %.2f 이상인 근거가 없어 답변을 만들지 않았습니다. "
                                "문서에서 질문에 답할 관련 근거를 찾지 못했습니다." % threshold}
            t0 = time.time()
            try:
                got = answer_mod.answer(q, hits)
            except llm.LLMError as e:
                return {"error": str(e), "used": []}
            return {**got, "latency": round(time.time() - t0, 2), "model": config.GEN_MODEL}

        with ThreadPoolExecutor(max_workers=2) as ex:
            before_ans, after_ans = ex.map(run, [before_hits, after_hits])
        return {"before": before_ans, "after": after_ans}


def serve():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    srv = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    print("rag-lab  http://%s:%d/" % (config.HOST, config.PORT))
    print("종료하려면 이 창에서 Ctrl+C를 누르세요.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
