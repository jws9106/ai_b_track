# -*- coding: utf-8 -*-
"""반도체 문서 근거 검색 HTTP API (JSON).

    python api_server.py        # http://127.0.0.1:8781

  GET /?q=질문[&k=3]                     벡터 검색 근거 청크 (k: 1~10, 기본 3)
  GET /api/evidence?q=질문[&k=3]          위와 같음
  GET /api/tool                          LLM 도구 정의(search_semiconductor_docs)
  GET /api/health                        서버·DB 상태

rag-sim 웹앱(8765)과 같은 chroma_db/를 읽기만 한다. 문서 적재는 웹앱에서 한다.
응답은 모두 JSON이다. 검색 결과는 근거 청크 배열만 돌려준다.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from lab import llm, store, tools  # noqa: E402
from lab.retrieve import retrieve_evidence  # noqa: E402

HOST = "127.0.0.1"
PORT = 8781
K_MAX = 10

# 실패 종류 → HTTP 상태 코드. 실패를 빈 결과로 바꾸지 않는다.
_STATUS = {"no_key": 503, "http_error": 502, "network_error": 504}


def _fields(h):
    return {key: h[key] for key in ("rank", "score", "document", "page", "chunk_index", "text")}


class Handler(BaseHTTPRequestHandler):
    server_version = "rag-lab-api"

    def log_message(self, fmt, *args):
        print("  %s" % (fmt % args))

    def _send(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", code)

    def _error(self, code, message, kind):
        self._json({"error": message, "kind": kind}, code)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ("/", "/api/evidence"):
            return self._evidence(parse_qs(url.query))
        if url.path == "/api/tool":
            return self._json(tools.SEMICONDUCTOR_SEARCH_TOOL)
        if url.path == "/api/health":
            s = store.status()
            return self._json({"ok": True, "chunks": s.get("total", 0),
                               "documents": [d["document"] for d in s.get("documents", [])]})
        self._error(404, "없는 경로입니다: %s" % url.path, "not_found")

    def _evidence(self, qs):
        query = (qs.get("q") or [""])[0].strip()
        if not query:
            return self._error(400, "질문(q)이 비어 있습니다. 예: /api/evidence?q=SRAM 소프트 오류 원인",
                               "bad_request")
        try:
            k = int((qs.get("k") or ["3"])[0])
        except ValueError:
            return self._error(400, "k는 정수여야 합니다.", "bad_request")
        if not 1 <= k <= K_MAX:
            return self._error(400, "k는 1~%d 사이여야 합니다." % K_MAX, "bad_request")
        try:
            hits = retrieve_evidence(query, k=k)
        except llm.LLMError as e:
            return self._error(_STATUS.get(e.kind, 502), str(e), e.kind)
        self._json([_fields(h) for h in hits])


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print("rag-lab 근거 검색 API: http://%s:%d" % (HOST, PORT))
    print("  예) http://%s:%d/api/evidence?q=SRAM%%20soft%%20error" % (HOST, PORT))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
