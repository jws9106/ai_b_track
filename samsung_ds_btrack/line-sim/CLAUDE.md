# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

상위 폴더의 `../CLAUDE.md`(저장소 전체 개요·line-sim 요약)와 함께 읽힙니다. 이 파일은 line-sim 안에서 작업할 때 필요한 세부 사항만 담습니다.

## 명령

이 폴더에서 실행합니다. Python 3.10 이상, 표준 라이브러리만 씁니다(`pip install` 불필요). 빌드·린터는 없습니다.

```powershell
$env:PYTHONUTF8 = '1'; python server.py              # http://127.0.0.1:8800/ (run_line.bat과 같음)
python server.py --port 8801                          # 포트 변경
python -m unittest discover -s tests -v               # 전체 테스트
python -m unittest discover -s tests -k test_foreign_origin_rejected   # 테스트 하나
```

## 구조

- **`sim.py`** — 데이터와 재생 상태의 유일한 출처입니다. import 시점에 `timeline.json`·`maintenance.json`을 `utf-8-sig`(BOM 있음)로 읽고, seq가 1부터 연속이며 `t`가 정렬되어 있는지 `assert`합니다. 전역 싱글턴 `PLAYBACK`이 `run_id`·오프셋·monotonic 시작 시각을 `RLock`으로 관리합니다.
  - `Playback.snapshot(params)`이 모든 조회의 관문입니다. `parse_qs` 형태 dict를 받아 `run_id` 불일치는 `LookupError`, 공개 범위를 넘는 `as_of_seq`는 `ValueError`를 던지고, `(status, as_of_seq까지의 이벤트 복사본)`을 돌려줍니다.
  - `lot_payload`·`maintenance_payload`는 snapshot 결과를 받아 응답을 만드는 순수 함수입니다. Lot은 `LOT-001` 하나만 있고(다른 값은 `KeyError`), 장비는 `EQUIPMENT` 다섯 개로 고정입니다.
- **`server.py`** — `ThreadingHTTPServer` + `BaseHTTPRequestHandler` 라우팅만 합니다. 예외 → 상태 코드 매핑이 규칙입니다: `LookupError`→409, `ValueError`/`TypeError`→400, 알 수 없는 경로→404. GET 조회는 경로 분기 **전에** `PLAYBACK.snapshot`을 먼저 호출하므로, 새 GET API도 같은 snapshot 결과를 쓰면 `run_id`/`as_of_seq` 고정이 자동으로 적용됩니다. POST는 Origin 검사(Host와 다르면 403) → 본문 16KB 제한 → JSON 객체 검증 → `/api/<action>` 디스패치 순서이며, 제어 명령은 `CONTROL` 튜플에 등록된 것만 받습니다.
- **정적 파일**은 `STATIC` 화이트리스트(`/static/app.js`, `/static/style.css`)와 `/`(`index.html`)만 제공합니다. 화면 파일을 새로 추가하면 `STATIC`에도 넣어야 하며, 임의 경로를 여는 방식으로 바꾸지 않습니다(`SecurityTest`가 `/.env`·소스 경로 404를 검증).
- **화면**(`index.html`, `static/app.js`) — 프레임워크 없이 `$`/`el`/`api` 헬퍼만 씁니다. 탭은 `.tab` 버튼의 `data-tab` 값과 `section#pane-<값>`을 짝지어 전환하므로, 탭 추가는 버튼과 섹션을 같은 이름으로 추가하는 것으로 끝납니다. 생산라인 탭은 1초마다 `/api/events?since=0` 전체를 다시 그립니다.

## 테스트

`tests/test_flow.py`는 실제 `server.Handler`를 포트 0의 서버로 프로세스 안에서 띄우고 urllib로 호출합니다. `PLAYBACK`이 전역 상태이므로 `setUp`에서 `sim.PLAYBACK.reset()`으로 매 테스트를 0초·일시 정지 상태로 되돌립니다. 시간 진행이 필요한 검증은 실시간 대기 대신 `POST /api/advance`로 시점을 옮깁니다. 데이터 기준 기대값: 60초 → seq 1~7 공개·Lot 위치 EQ-B, 180초 → 13개.

## 6교시 확장 작업 (API_GUIDE.md 2부)

이 앱은 의도적으로 감시·판정·조사 기능이 **없는** 출발 상태입니다. 단계별 기능 요청이 오면 `API_GUIDE.md` 2부의 해당 단계 명세를 먼저 읽고 문구·필드명·상태값·지시문을 그대로 구현합니다. 명세가 정한 파일 배치는 다음과 같습니다.

- 1단계(감시 탭): `index.html`·`static/app.js`·`style.css`만 수정하고 서버는 건드리지 않습니다.
- 2단계: `openai_client.py`(urllib만 사용, 테스트용 모듈 변수 `TRANSPORT(endpoint, payload) -> (http_status, body)`), `watch.py`(감시·판정 상태, 호출 간격·동시 1건 제한), `server.py`에 `/api/config`·`/api/watch/*`·`/api/decisions/test` 추가. 시간 상수는 테스트에서 줄일 수 있게 모듈 변수로 둡니다.
- 3단계: `investigator.py`. 조회 도구는 HTTP를 다시 부르지 않고 `PLAYBACK.snapshot({'run_id': [감시 run_id], 'as_of_seq': [str(seq)]})` + `sim`의 payload 함수를 직접 호출하며, 도구 오류는 예외가 아니라 `{"error": ...}`로 모델에 돌려줍니다.
- `.env`는 이 폴더의 `.env`(gitignore 대상)를 서버만 읽습니다. 테스트는 실제 API를 호출하지 않고 `TRANSPORT`로 가짜 응답을 끼웁니다.
