# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

상위 폴더의 `CLAUDE.md`에 저장소 공통 규칙과 agent-sim 개요가 있습니다. 이 파일은 그 내용을 반복하지 않고, agent-sim 안에서 작업할 때 필요한 세부 사항만 적습니다. 화면 기능 설명은 `README.md`에 있습니다.

## 실행

```powershell
.\run.bat                              # PYTHONUTF8=1 설정, .env 없으면 중단
$env:PYTHONUTF8=1; python app.py        # 직접 실행
$env:AGENT_LAB_NO_BROWSER=1             # 시작 시 브라우저 자동 열기를 끔
```

- 표준 라이브러리만 쓰며 자동 테스트·린터는 없습니다. 확인은 앱을 띄워 화면 또는 `/api/*`로 합니다.
- 시작할 때 `orchestrator.cleanup_stale()`이 지난 실행에서 남은 연구원 프로세스(8771·8772)를 정리합니다. `/info`가 돌려주는 `role`이 일치할 때만 종료합니다.
- `lab/`이나 `agents/`를 고치면 본 서버뿐 아니라 **연구원 자식 프로세스도 다시 띄워야** 반영됩니다(앱 재시작 시 자동 정리, 또는 화면에서 중지 후 시작).

## 구조에서 놓치기 쉬운 점

- **POST 직렬화**: `app.py`의 모든 POST는 `LOCK` 하나로 줄 세워 처리됩니다. 연구 중에도 받아야 하는 경로만 `@route(path, lock=False)`로 등록합니다(`/api/research/stop`). GET 중 `/api/state`만 락을 잡고, `/api/context`·`/api/agents`·`/api/research/progress`는 락 없이 읽습니다(연구·채팅 중에도 화면이 갱신되어야 하므로). 새 엔드포인트를 추가할 때 이 구분을 지킵니다.
- **도구 목록 조립**(`lab/registry.py`의 `build`): 내장 메모 도구 → MCP 도구 순으로 합치고, 이름이 겹치면 먼저 등록된 쪽(내장)이 남습니다. 각 항목은 `name/description/parameters/source/call` 형태이며, `call(args)`가 실제 실행입니다. MCP 스키마는 `mcp_client.clean_schema`가 `ALLOWED_KEYS`만 남기고 union을 접어 OpenAI function 형식에 맞춥니다.
- **역할별 도구 배분**(`lab/roles.py`의 `ROLES`·`tools_for`): 조사 담당은 `tools: "mcp"` + `web_search: True`, 실행 담당은 `run_python` + `read_data_file`만 받습니다. 내장 메모 도구는 어느 연구원에게도 주지 않습니다. 연구원 프로세스는 각자 `mcp_config.json`을 읽어 MCP에 따로 연결합니다.
- **연구원 프로세스 계약**(`agents/_serve.py`): `GET /info`(역할·pid·도구 목록), `POST /task`(`{"instruction": ...}` → 결과 + `trace`). 오케스트레이터는 `_send`로 `/task`를 부르며 타임아웃은 600초입니다. 후속 질의는 `orchestrator._SESSION`에 앞선 대화를 보관해 이어 갑니다(`/api/research/reset`으로 초기화).
- **루프 상한**: `lab/config.py`의 `MAX_TOOL_STEPS`(도구 탭 6), `ORCH_MAX_STEPS`(연구책임자 10), `AGENT_MAX_STEPS`(연구원 10).
- **OpenAI 호출**(`lab/llm.py`): `store: false`, `reasoning.effort = none`, temperature 0. 5xx·네트워크 오류는 1회 재시도하고, 429는 `QuotaExceeded`로 즉시 올립니다. 내장 웹 검색은 `tools`에 `{"type": "web_search"}`를 넣어 켭니다.
- **MCP 설정 파일**: `mcp_catalog.json`은 `{이름: {"spec": ...}}` 형태의 후보 목록, `mcp_config.json`은 `{"mcpServers": {...}}` 형태의 현재 연결입니다. 설정을 바꾸면 `mcp_client.reset()`으로 캐시를 비워 다음 `build`에서 다시 연결합니다. 키가 없는 서버는 그 서버만 오류를 돌려주고 나머지는 계속 씁니다.
- **메모 경로**: `config.notes_path()`는 `state/data_path.txt`가 있으면 그 경로를 씁니다. 경로가 잘못되어도 앱은 죽지 않고 도구만 오류를 돌려줘야 합니다.
- **업로드 크기**: 파일은 base64로 POST 본문에 실리며 `MAX_BODY`(8 MiB)로 제한됩니다.
