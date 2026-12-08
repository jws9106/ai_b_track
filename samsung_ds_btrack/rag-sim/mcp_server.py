# -*- coding: utf-8 -*-
"""rag-lab MCP 서버: 반도체 문서 근거 검색 도구(search_semiconductor_docs)를 MCP로 제공한다.

    python mcp_server.py              # Streamable HTTP, http://127.0.0.1:8780/mcp
    python mcp_server.py --stdio      # stdio (클라이언트가 자식 프로세스로 띄울 때)

rag-sim 웹앱(8765)과 같은 chroma_db/를 읽기만 하므로, 문서 적재는 웹앱에서 한다.
키는 이 폴더의 .env(OPENAI_API_KEY)에서 읽고, 질문 임베딩에만 쓴다.
"""
import os
import sys

from typing import Annotated

import anyio
from mcp.server import MCPServer
from pydantic import Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import llm, tools  # noqa: E402
from lab.retrieve import retrieve_evidence  # noqa: E402

HOST = "127.0.0.1"
PORT = 8780

server = MCPServer(
    name="rag-lab-semiconductor",
    instructions=(
        "반도체 품질·신뢰성 문서 검색 서버(Samsung DS 품질 핸드북, ST AN4750 STM32 소프트 오류 대응, "
        "TI SLZA002 패키지 습기 민감도(MSL), Baumann 소프트 오류 완화 논문). "
        "반도체 관련 질문에 답하기 전에 search_semiconductor_docs로 근거를 찾고 출처를 밝힌다."
    ),
)


def _search(query):
    hits = retrieve_evidence(query, k=3)
    return [
        {
            "rank": h["rank"],
            "score": h["score"],
            "document": h["document"],
            "page": h["page"],
            "chunk_index": h["chunk_index"],
            "text": h["text"],
        }
        for h in hits
    ]


@server.tool(
    name=tools.SEMICONDUCTOR_SEARCH_TOOL["name"],
    description=tools.SEMICONDUCTOR_SEARCH_TOOL["description"],
)
async def search_semiconductor_docs(
    query: Annotated[str, Field(
        min_length=1,
        description=tools.SEMICONDUCTOR_SEARCH_TOOL["parameters"]["properties"]["query"]["description"],
    )],
) -> dict:
    try:
        # 임베딩 API 호출과 ChromaDB 조회는 블로킹이므로 스레드에서 실행한다.
        results = await anyio.to_thread.run_sync(_search, query)
    except llm.LLMError as e:
        # 실패를 빈 결과로 바꾸지 않는다: 도구 오류(isError)로 돌려준다.
        raise RuntimeError("[%s] %s" % (e.kind, e)) from e
    return {"query": query, "results": results}


if __name__ == "__main__":
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        print("rag-lab MCP 서버: http://%s:%d/mcp" % (HOST, PORT), file=sys.stderr)
        server.run("streamable-http", host=HOST, port=PORT)
