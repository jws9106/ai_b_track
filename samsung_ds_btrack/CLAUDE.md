# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 저장소 개요

교육용 로컬 웹앱 세 개가 서로 독립적으로 들어 있습니다. 공유 코드·공유 의존성이 없으므로 **작업은 항상 해당 앱 폴더 안에서** 하고, 명령도 그 폴더에서 실행합니다. 프런트엔드 빌드 과정과 린터 설정은 없습니다.

| 폴더 | 내용 | 포트 | 의존성 |
|---|---|---|---|
| `agent-sim/` | agent-lab: 도구 호출 · MCP · 멀티 에이전트 위임 | 8770 (연구원 8771·8772) | 표준 라이브러리만 |
| `rag-sim/` | rag-lab: PDF 파싱 → 청킹 → 임베딩(ChromaDB) → 검색·답변 | 8765 | `chromadb`, `pypdf` |
| `line-sim/` | 모의 생산라인(합성 이벤트 재생) | 8800 | 표준 라이브러리만 |
| `PDFs/` | rag-sim에 올려 볼 참고 PDF | – | – |

세 앱 모두 OpenAI API(`gpt-5.6-luna`, Responses API)를 HTTP로 직접 호출하며, 키는 각 앱 폴더의 `.env`(`OPENAI_API_KEY=`)에서 읽습니다. **`.env`의 실제 키 값은 읽거나 출력하지 않습니다.** `.env.example`에는 키가 없습니다.

## 명령

Windows에서는 각 폴더의 `run.bat` / `run_line.bat`이 `PYTHONUTF8=1`을 설정한 뒤 실행합니다. 직접 실행할 때도 `PYTHONUTF8=1`을 설정해야 한글 입출력이 깨지지 않습니다.

```powershell
# agent-sim (.env 필요)
cd agent-sim; python app.py

# rag-sim
cd rag-sim; python -m pip install -r requirements.txt; python app.py

# line-sim (처음 상태는 키 불필요)
cd line-sim; python server.py

# line-sim 테스트 (테스트는 이 앱에만 있음)
cd line-sim; python -m unittest discover -s tests
cd line-sim; python -m unittest discover -s tests -k test_advance_reveals_events_in_order
```

Python 코드를 고치면 서버를 재시작해야 반영되고, `static/`의 화면 파일은 브라우저 새로고침만으로 반영됩니다.

## 아키텍처

### agent-sim
- `app.py`가 HTTP 서버이자 `/api/*` 라우터입니다. 도구 호출 흐름은 `lab/registry.py`(내장 메모 도구 + MCP 도구를 한 목록으로 합치고 화면에서 고친 설명문을 덮어씀) → `lab/runner.py`(결정은 LLM, 실행은 runner)로 이어집니다.
- 에이전트 탭은 **세 개의 별도 프로세스**입니다. `lab/orchestrator.py`가 연구책임자이며, `agents/research_agent.py`(:8771)와 `agents/experiment_agent.py`(:8772)를 자식 프로세스로 띄우고 `delegate_*` function call로 일을 맡깁니다. 연구원은 `agents/_serve.py`를 통해 HTTP로 응답하고, 보고에 자기 API 호출·도구 실행 기록(`trace`)을 실어 보냅니다.
- 역할 경계는 `lab/roles.py`의 지시문으로, 도구 경계는 코드로 나뉩니다. 조사 담당은 실행 도구를, 실행 담당은 조사 도구를 볼 수 없고, 연구원끼리는 서로 호출할 수 없습니다. 이 분리를 깨지 않습니다.
- `/api/research`는 연구가 끝날 때까지 락을 쥐고 응답을 보류합니다. 그래서 진행 상황(`/api/research/progress`)과 중지(`/api/research/stop`)는 락 밖에서 처리합니다. 중지는 다음 위임만 막고, 이미 맡긴 일은 끊지 않습니다.
- `run_python`(`lab/sandbox.py`)은 별도 프로세스에서 20초 제한, 출력 4000자로 실행되며, 허용 모듈은 `lab/config.py`의 `PY_ALLOWED_IMPORTS`에 있습니다. `read_data_file`(`lab/datafile.py`)과 화면의 파일 업로드·삭제는 `data/research/` 안에서만 동작합니다.
- MCP(`lab/mcp_client.py`)는 stdio와 Streamable HTTP를 지원합니다. `mcp_catalog.json`과 `mcp_config.json`에는 키를 `${VAR}` 자리표시자로만 적고, 실제 값은 연결할 때 `.env`에서 읽어 메모리에만 채웁니다.
- 모델을 바꿀 때는 `lab/config.py`의 `GEN_MODEL`과 `CONTEXT_WINDOW_TOKENS`를 함께 수정합니다. Context Window 계기판(`lab/context_window.py`, `/api/context`)은 텍스트 길이를 기준으로 추정하므로 추가 API 호출을 하지 않습니다.
- `state/`(화면에서 고친 설명문·역할 문구)와 `data/notes.json`은 실행 중 생기는 파일이며 gitignore 대상입니다. 메모 초기화 시 `data/seed/notes.json`으로 되돌립니다.

### rag-sim
- 호출 흐름은 `static/app.js` → `lab/web.py`(HTTP 서버·API·현재 작업 상태) → 기능별 모듈(`parsing` · `chunking` · `store` · `answer`)입니다. 임베딩과 답변 생성은 모두 `lab/llm.py`를 거칩니다.
- 파싱·청킹 결과는 **서버 메모리에만** 있어서 서버를 재시작하면 사라집니다. 업로드한 PDF는 `data/`, 벡터는 `chroma_db/`(컬렉션 `rag_lab`)에 저장되며, 둘 다 gitignore 대상입니다.
- 모델, 포트, 청킹 크기·전략, top-K 기본값은 모두 `lab/config.py`에 있습니다. 임베딩 모델은 `text-embedding-3-small`(1536차원)입니다. OCR은 지원하지 않습니다.
- 검색(`/api/search`)은 `mode`로 갈립니다: `hybrid`(기본, `lab/hybrid.py`가 벡터·BM25 순위를 RRF `Σ1/(60+rank)`로 합침) · `vector` · `bm25`(`lab/bm25.py`, 영문 단어 + 한글 문자 바이그램). `hyde`를 켜면 `lab/hyde.py`가 **영문** 가상 답변을 만들어 질문 벡터와 평균 내고, BM25에는 질문 + 가상 답변을 넣습니다. 영문 고정은 Responses API의 `instructions`와 한글 비율 재시도 1회로 지킵니다.
- BM25 색인은 메모리 캐시이며 `store.version()`이 바뀌면(적재·삭제·초기화) 다시 만듭니다. `store`에 기록을 바꾸는 함수를 추가할 때는 버전도 올려야 합니다.
- Chroma `add`는 이미 있는 id를 조용히 건너뜁니다. 그래서 `/api/embed`는 같은 문서의 이전 기록을 먼저 지운 뒤 적재합니다.
- 의미 기반 청킹(`chunking.chunk_semantic`)은 이웃 문장 유사도가 하위 `SEMANTIC_PERCENTILE`(20%) 지점보다 낮은 곳에서 나누고, 크기 상한도 함께 적용합니다. 그래프용 프로파일은 `data/semantic_profiles/`에 문서별 JSON으로 저장되고, 문서 삭제·초기화 때 함께 지워집니다.
- 근거 문장 강조(`lab/highlight.py`)는 청크를 문장으로 나눠 임베딩하므로 검색 한 번에 임베딩 호출이 추가됩니다.
- ⑤ 재정렬 탭(`lab/rerank.py`, `/api/rerank`)은 벡터 후보마다 Decisions API(`gpt-6-luna`, predicate 질문 `is_answer_evidence`)를 병렬(`RERANK_WORKERS`)로 호출해 확률순으로 다시 정렬합니다. 거절·형식 오류·네트워크 오류는 0으로 바꾸지 않고 `status`로 남겨 맨 뒤에 둡니다. 기준값을 넘는 근거가 없으면 답변을 생성하지 않고 안내 문구를 돌려줍니다. 결과는 `rerank_id`로 `RERANKS`(최근 20개)에 보관하며, `/api/rerank/answer`는 이 id로 기준값만 바꿔 답변을 다시 만듭니다(모르는 id는 409).
- rag-sim에는 자동 테스트가 없습니다. 모듈 단위로 확인할 때는 `lab.llm.decide`·임베딩 함수를 가짜로 바꿔 끼워 오프라인으로 실행합니다.

### line-sim
- `sim.py`가 `timeline.json`·`maintenance.json`의 합성 이벤트를 monotonic 시계에 맞춰 공개하고(180초 동안 13개 이벤트), `server.py`는 HTTP 라우팅만 담당합니다. API 계약은 `API_GUIDE.md` 1부에 있습니다(`run_id` 불일치 409, 잘못된 인자 400, `as_of_seq`로 조회 시점 고정).
- 서버는 `127.0.0.1`에만 바인딩합니다. `/`, `/static/app.js`, `/static/style.css`만 제공하고 `.env`·소스·데이터 원본은 제공하지 않습니다. 다른 Origin에서 온 제어 요청은 403으로 거부합니다. 이 보안 동작은 `tests/test_flow.py`의 `SecurityTest`가 검증합니다.
- 이 앱은 실습 과제의 출발점입니다. 감시 탭 → 판정 Agent(Decisions API, `gpt-6-luna`) → 조사 Agent(Responses API + 조회 도구, `gpt-5.6-luna`)를 단계별로 추가하며, 각 단계의 명세와 OpenAI 호출 형식은 `API_GUIDE.md` 2부에 있습니다. 기능을 추가할 때는 이 명세를 그대로 따릅니다. 명세상 제약은 다음과 같습니다.
  - 키는 서버만 읽고, 브라우저에서 OpenAI를 직접 호출하지 않습니다.
  - 자동 재시도를 하지 않습니다.
  - 실패를 0 같은 값으로 바꾸지 않고 실패 종류로 기록합니다.
  - 합성 데이터 파일의 값을 바꾸지 않습니다.
