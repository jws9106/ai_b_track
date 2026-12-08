# agent-lab

AI에게 도구를 제공하고 일을 맡기는 로컬 웹앱입니다. 화면에서 세 가지를 다룹니다.

- **도구** — 메모 도구 다섯 개(검색·저장·삭제·내용 수정·제목 수정)를 AI가 골라 씁니다. 설명문과 역할 문구를
  화면에서 바로 고칠 수 있습니다. 「API 호출 내역」에 OpenAI로 보낸 요청 본문, 돌아온 응답,
  그 사이에 앱이 실행한 도구가 일어난 순서대로 그대로 보입니다.
- **MCP** — 외부 도구 서버를 붙입니다. 로컬 PC에서 실행되는 서버와 원격 HTTP 서버를
  연결할 수 있습니다. 왼쪽 상단에 Streamable HTTP 서버 주소를 입력하고 [추가하고 연결]을 누르면
  서버 목록에 저장됩니다. 기본 서버 목록은 비어 있습니다. 왼쪽에서 연결·해제를 관리하고,
  오른쪽에서 앱이 사용할 수 있는 내장 도구와 MCP 도구를 확인합니다. 등록한 주소는 재시작 후에도 유지됩니다.
- **에이전트** — 연구책임자가 연구원 둘에게 일을 맡깁니다.
  세 프로세스가 각각 뜨고, 누가 무엇을 맡기고 무엇을 돌려받는지가 실행 기록에
  대화처럼 실시간으로 쌓입니다. 보고를 펼치면 연구원이 안에서 실행한 코드·읽은 파일과
  연구원 자신의 API 호출 내역이 보입니다. 위쪽 그래프는 지금 누가 일하는 중인지를 그리고,
  [중지]로 다음 위임부터 멈출 수 있습니다. 예시 질문 칩으로 요청을 채우고, 꺼져 있는 연구원은
  연구를 시작할 때 자동으로 뜹니다. 연구 자료 파일(`data/research/`)은 화면에서 올리고 지울 수 있습니다.

`run.bat` 또는 `python app.py`로 실행합니다. 실행 모드를 선택하는 환경변수는 없습니다.

파이썬 표준 라이브러리만 씁니다. `pip install`이 필요 없습니다.

## Context Window 상태

도구 탭 최상단의 두 바에서 전체 용량 대비 사용률과 Instructions / Tools / Context 비중을 확인합니다. 바와 범례에 마우스를 올리거나 키보드로 초점을 옮기면 토큰 수·사용량 내 비중·최대 용량 대비 비율을 표시합니다.

- 전체 현황: API 응답 뒤에는 **마지막 호출의 입력 + 출력 토큰**을 사용합니다. 여러 호출의 청구 토큰을 누적한 값과 다릅니다. 응답 대기 중과 도구 결과 추가 직후에는 로컬 추정값을 표시합니다.
- 상세 현황: Instructions는 적용한 역할 지시문, Tools는 도구 이름·설명·매개변수 스키마(연결된 MCP 포함), Context는 요청마다 맨 앞에 넣는 메모 전체(그 시점의 메모 파일)와 이번 요청의 메시지·응답·도구 호출·실행 결과입니다. 항목별 수치는 텍스트 길이 기반 추정이며, 응답 뒤에는 API 입력 합계에 비례 배분하고 출력 토큰을 Context에 더합니다. 실제 tokenizer나 API가 항목별로 측정한 값은 아닙니다.
- 요청마다 새 히스토리로 시작합니다. 입력창에만 작성한 미전송 문장은 포함하지 않습니다. 완료 후 마지막 상태를 유지하며, 역할·도구 구성을 변경해 적용하면 새 구성의 초기 추정값으로 갱신합니다. 처리 중에는 0.5초 간격으로 상태를 조회합니다.
- 현재 `gpt-5.6-luna`의 최대 용량은 1,050,000토큰입니다. 모델을 바꾸면 `lab/config.py`의 `GEN_MODEL`과 `CONTEXT_WINDOW_TOKENS`를 함께 수정합니다. [공식 모델 사양](https://developers.openai.com/api/docs/models/gpt-5.6-luna), [토큰 집계 안내](https://developers.openai.com/api/docs/guides/token-counting).
- 계기판을 위해 추가 OpenAI API 호출이나 패키지 설치를 하지 않습니다. `lab/context_window.py`가 계산하고 `/api/context`가 상태를 제공합니다.

도구 탭 하단 순서는 **메모 데이터(데이터 경로 포함) → API 호출 내역**입니다. 메모 제목 바로 아래에서 실제 데이터 경로를 읽기 전용으로 확인하고, 메모는 제목·내용 2열 테이블에서 한 행씩 확인합니다.

## 실행

ZIP을 압축 해제한 뒤 `app.py`가 있는 `agent-lab` 폴더에서 터미널을 엽니다.
Python이 설치되어 있어야 합니다. 별도 패키지 설치는 필요하지 않습니다.

```powershell
Copy-Item .env.example .env
notepad .env
```

`.env`의 `OPENAI_API_KEY=` 뒤에 발급받은 API 키를 입력하고 저장합니다.

```powershell
.\run.bat
```

브라우저가 `http://127.0.0.1:8770/`을 엽니다. 세 탭은 항상 표시됩니다. 에이전트 탭에서 연구원을 시작하면 해당 프로세스가
8771 · 8772 포트에 뜹니다. 창을 닫으면 자식 프로세스까지 정리됩니다.
지난 실행이 남아 있으면 시작할 때 먼저 정리합니다.

## 폴더

```
app.py                      HTTP 서버 · /api/* · 화면 상태
run.bat                    도구·MCP·에이전트 탭을 함께 실행
mcp_catalog.json            연결할 수 있는 MCP 서버 목록 (화면에서 고른다).
                            키가 필요한 서버는 ${VAR} 자리표시자로 적는다
mcp_config.json             지금 붙어 있는 서버. 처음에는 비어 있다

lab/config.py               모델 · 포트 · 실행 통제 값
lab/llm.py                  OpenAI Responses API 호출 (function calling · 내장 웹 검색)
lab/tools.py                내장 도구 memo_tool_1~5 (검색·저장·삭제·내용 수정·제목 수정)
lab/registry.py             내장 도구 + MCP 도구를 한 목록으로. 설명문 덮어쓰기
lab/mcp_client.py           MCP 클라이언트 — stdio 와 Streamable HTTP
lab/runner.py               도구를 쓰는 대화 루프. 결정은 LLM, 실행은 이 파일
lab/roles.py                세 역할의 지시문과 도구 배분
lab/orchestrator.py         자식 프로세스 기동·종료, delegate_* 도구, 위임 로그, 후속 질의 세션
lab/sandbox.py              run_python — 20초 제한, 허용 모듈만, 오류를 그대로 돌려줌
lab/datafile.py             read_data_file — data/research 안의 파일만 읽기 전용.
                            화면의 파일 올리기·지우기도 이 폴더 안에서만 동작

agents/_serve.py            연구원 한 명을 HTTP 서버로 띄우는 공통 코드
agents/research_agent.py    자료조사 연구원 (:8771) — MCP 도구 + 웹 검색
agents/experiment_agent.py  실험수행 연구원 (:8772) — run_python + read_data_file

data/notes.json             메모 데이터. 화면의 초기화 버튼이 seed/notes.json으로 되돌린다
data/research/line_transition.csv   연구 자료 (신규 공정 라인 전환의 사업 가정, 가상)
state/                      화면에서 고친 설명문·역할 문구, 기존 데이터 경로 설정 (실행 중 생김)
static/                     index.html · app.js · style.css
```

## 동작 방식

- 검색·저장·삭제 도구의 파라미터는 `text` 하나이고, 내용 수정(`memo_tool_4`)은 `keyword`·`text`, 제목 수정(`memo_tool_5`)은 `keyword`·`title`입니다. 두 수정 도구는 가장 잘 맞는 메모가 한 건일 때만 바꿉니다. 내용 수정은 제목을 건드리지 않고, 제목이 맞지 않으면 AI가 사용자에게 묻습니다. 제목은 사용자가 새 제목을 말했을 때만 바꿉니다. 설명문은 화면에서 고치면 바로
  반영되고 `state/`에 남습니다. 초기화 버튼이 기본값으로 되돌립니다.
- 메모 데이터 제목 아래에 현재 데이터 경로를 읽기 전용으로 표시합니다.
  메모는 제목·내용 2열 테이블로 표시하며, 저장·삭제·초기화 후 목록이 갱신됩니다.
- MCP 키 — 키가 필요한 서버는 설정에 `${API_KEY}`처럼 이름만 적습니다.
  값은 연결하는 순간 `.env`에서 읽어 메모리에서만 채우므로 `mcp_catalog.json`에도
  `mcp_config.json`에도 키가 남지 않습니다. 값이 없으면 그 서버만 오류를 돌려주고
  나머지는 그대로 씁니다.
- 에이전트 탭 — 역할의 경계는 지시문으로, 도구의 경계는 코드로 나뉩니다. 조사 담당은
  실행 도구를 볼 수 없고 실행 담당은 조사 도구를 볼 수 없습니다. 연구원끼리는 서로를
  부를 수단이 없습니다. 위임은 function call이라 지시문 원문과 반환값이 로그에 그대로
  찍힙니다. 1차 질문 뒤 후속 질의는 같은 세션에서 이어집니다.
- 연구원의 보고에는 그 연구원이 OpenAI와 주고받은 요청·응답과 실행한 도구의 순서 기록(`trace`)이
  함께 실려 옵니다(`agents/_serve.py` → `lab/orchestrator.py`의 로그). 화면은 이것으로 "연구원이 한 일"과
  "연구원의 API 호출 내역"을 펼쳐 보입니다.
- 진행 그래프와 대화방 — `/api/research`는 연구가 끝날 때까지 응답을 쥐고 있으므로, 화면은
  락을 잡지 않는 `/api/research/progress`를 따로 물어 진행 중인 위임 로그를 그립니다.
  연구원을 띄우는 동안에는 `starting`으로 표시됩니다.
  [중지]도 같은 이유로 락 밖(`/api/research/stop`)에서 받습니다. 이미 맡겨 둔 일을
  끊지는 못하고, 다음 차례를 시작하지 않는 방식입니다.

## 실행 통제 (`run_python`)

별도 프로세스 · 20초 제한 · 출력 4000자 · 재시도 2회. 허용 모듈은 `lab/config.py`의
`PY_ALLOWED_IMPORTS`에 있습니다 (math, random, statistics, csv, json, itertools, collections,
datetime, re, time, heapq, functools, bisect, fractions, decimal, pathlib).

## 모델

생성 `gpt-5.6-luna`, `reasoning.effort = none`, temperature 0. 서버에 대화를 남기지 않습니다(`store: false`).
내장 웹 검색은 `tools`에 `{"type": "web_search"}`를 넣어 켭니다. 직접 만든 함수와 같은 요청에 넣을 수 있습니다.

## 초기 상태와 개발 시작

처음 받은 상태에서는 MCP 연결이 비어 있고 메모는 기본 예제로 초기화되어 있습니다.
연구 자료에는 기본 `line_transition.csv`만 포함됩니다. 실행 기록과 화면에서 변경한 설정은 포함하지 않습니다.
`.env.example`에는 키가 없으며, 실제 `.env`는 각자의 PC에서 만듭니다.

Claude Code에서 이 폴더를 열고 다음과 같이 요청할 수 있습니다.

> README와 소스 코드를 읽고 도구·MCP·에이전트 탭의 동작 흐름과 수정할 파일을 설명해 주세요. .env의 실제 키 값은 읽거나 출력하지 마세요. 아직 코드를 수정하지 마세요.

`app.py`에서 요청 처리를, `static/`에서 화면을 확인할 수 있습니다.
도구 호출 흐름은 `lab/registry.py` → `lab/runner.py`, 에이전트 위임은 `lab/orchestrator.py`와 `agents/`에서 확인합니다.
