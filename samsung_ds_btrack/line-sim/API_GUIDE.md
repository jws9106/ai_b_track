# line-sim API 계약

주소: `http://127.0.0.1:8800`. Python 표준 라이브러리만 사용하며 모든 API는 UTF-8 JSON입니다. 서버는 127.0.0.1에만 바인딩합니다. 합성 데이터는 timeline.json과 maintenance.json에서 읽고 값을 바꾸지 않습니다. GET `/`은 브라우저 화면이고 `/static/app.js`, `/static/style.css`만 함께 제공합니다. 데이터 원본 파일·`.env`·소스 파일·임의 경로는 HTTP로 제공하지 않습니다.

이 문서는 두 부분입니다. **1부**는 지금 폴더에 이미 있는 모의 생산라인 API, **2부**는 6교시에 Claude Code로 추가할 감시 탭·판정 Agent·조사 Agent의 명세와 OpenAI 호출 형식입니다. 2부는 요청 Prompt가 참고하는 자료입니다.

---

# 1부. 모의 생산라인 API (이미 있음, 키 불필요)

## 공통 응답

`schema_version: 1`, `synthetic: true`, `run_id`, `sim_seconds`, `duration: 180`, `released_count`, `as_of_seq`, `playing`, `complete`를 포함합니다. 서버 시작 시 0초·일시 정지 상태로 t=0 이벤트 한 개가 공개됩니다. 시계는 시스템 시각 조정의 영향을 받지 않는 monotonic 기준입니다.

## 조회

- `GET /api/status`: 공통 상태.
- `GET /api/events?since=0`: 공통 상태와 `events` 배열. 공개된 이벤트 중 seq가 since보다 큰 항목을 순서대로 반환합니다.
- `GET /api/lot/LOT-001`: 공통 상태, `lot_id`, `route`(장비·챔버 객체 배열), `current_location`, `events`. 이벤트의 lot_id로 연결하며 미래 공정은 넣지 않습니다.
- `GET /api/maintenance?equipment=EQ-A`: 공통 상태와 `records` 배열. 이 정비 데이터는 모두 Lot 투입 전의 과거 기록입니다.

모든 조회에는 선택적으로 `run_id`와 `as_of_seq`를 넣을 수 있습니다. 다른 run_id는 409, 현재 공개 범위를 넘는 as_of_seq나 잘못된 인자는 400입니다. 조회 가능한 마지막 seq를 고정하려면 서버 응답의 run_id와 as_of_seq를 이후 모든 도구 조회에 함께 넣습니다. 알 수 없는 주소와 Lot은 404입니다. 오류는 `error` 필드로 설명합니다.

## 제어

아래 POST는 JSON 객체를 받습니다.

- `POST /api/reset`에 `{}`: 새 run_id, 0초, 일시 정지. `{"play": true}`면 초기화 후 즉시 재생합니다.
- `POST /api/play`에 `{}`: 현재 위치에서 재생합니다.
- `POST /api/pause`에 `{}`: 현재 위치에서 일시 정지합니다.
- `POST /api/advance`에 `{"to": 180}`: 해당 초까지 공개하고 일시 정지합니다. 0~180 범위에서 앞으로만 이동합니다. 뒤로 가려면 reset합니다.

제어 응답도 공통 상태를 반환합니다. 다른 웹사이트의 Origin이 있는 제어 요청은 403으로 거부합니다. 최대 요청 본문은 16KB입니다.

## 확인할 동작

1. 초기화 후 공개 이벤트는 seq 1뿐입니다.
2. 60초까지 이동하면 seq 1~7만 보이고, Lot 현재 위치는 EQ-B입니다.
3. 180초까지 이동하면 13개가 보입니다. 이때 as_of_seq=7로 조회하면 여전히 7번까지만 보입니다.
4. 초기화한 뒤 이전 run_id를 사용하면 409가 납니다.
5. 없는 주소, 미래 시점, 잘못된 숫자는 오류 응답을 돌려주고 서버는 계속 동작합니다.


---

# 2부. 6교시에 추가할 감시 탭과 Agent (Claude Code로 만듭니다)

3단계로 만듭니다. **1단계 감시 탭**(화면만, 키 불필요) → **2단계 판정 Agent**(Decisions) → **3단계 조사 Agent**(Responses + 도구). 각 단계 요청 Prompt는 이 문서의 해당 "N단계 명세"를 읽고 그대로 구현하라고 지시합니다.

## 키와 모델

- 키는 `line-sim\.env`의 `OPENAI_API_KEY=` 한 줄입니다. 서버만 읽고, 브라우저·화면·서버 로그·오류 메시지에는 나오지 않습니다. 브라우저는 OpenAI에 직접 접근하지 않습니다.
- Decisions 모델 `gpt-6-luna`, 조사 Agent(Responses API) 모델 `gpt-5.6-luna`.
- 자동 재시도는 하지 않습니다. 실패는 0 같은 값으로 바꾸지 않고 실패 종류로 기록합니다.

## OpenAI 호출 형식

**Decisions** — `POST https://api.openai.com/v1/decisions` (헤더 `Authorization: Bearer <키>`)

```json
{
  "model": "gpt-6-luna",
  "input": "판정할 텍스트",
  "questions": [
    {"type": "predicate", "name": "needs_investigation", "instructions": "판정 조건 문장"}
  ]
}
```

응답: `answers` 배열에서 `name`이 같은 항목을 찾습니다.

```json
{"answers": [{"type": "predicate", "name": "needs_investigation", "probability": 0.87}], "usage": {"...": "..."}}
```

`probability`는 0~1 숫자이고 0이나 1도 정상 값입니다. 반올림·보정하지 않습니다. 항목이 없거나 숫자가 아니면 형식 오류, `type`이 `refusal`이면 거부입니다.

**Responses (조사 Agent)** — `POST https://api.openai.com/v1/responses`

```json
{
  "model": "gpt-5.6-luna",
  "instructions": "시스템 지침",
  "input": [{"role": "user", "content": "..."}],
  "tools": [{"type": "function", "name": "get_events", "description": "...",
             "parameters": {"type": "object", "properties": {"from_seq": {"type": "integer"}}, "required": ["from_seq"]}}],
  "tool_choice": "auto",
  "store": false,
  "reasoning": {"effort": "none"}
}
```

응답의 `output` 배열에는 `{"type": "function_call", "name", "arguments"(JSON 문자열), "call_id"}` 또는 `{"type": "message", "content": [{"type": "output_text", "text": "..."}]}`가 들어 있습니다. 도구를 실행했으면 `output` 항목을 그대로 `input`에 이어 붙이고 `{"type": "function_call_output", "call_id": ..., "output": "<결과 JSON 문자열>"}`을 추가해 다시 호출합니다. `message`만 나오면 최종 답변입니다.

---

## 1단계 명세: 감시 탭 (화면만, 서버·키 변경 없음)

`index.html`, `static/app.js`(필요하면 `style.css`)만 고칩니다. 서버와 기존 [생산라인] 탭은 그대로 둡니다.

- 탭 `감시`를 추가합니다.
- `감시 시작` 버튼: `POST /api/reset`에 `{"play": true}`를 보내 처음부터 재생하고 감시를 시작합니다. `감시 중지` 버튼: 감시만 멈춥니다(재생은 건드리지 않음). 감시는 시작 후 180초가 지나도 자동으로 멈춥니다.
- 감시 상태: 대기 / 감시 중 / 중지 + 사유(180초 경과, 사용자 중지)와 경과 시간.
- 감시 중에는 2초마다 `GET /api/events?since=<마지막 seq>`로 새 이벤트를 가져와 표에 한 줄씩 추가합니다(같은 seq는 한 번만).
- 표 열: seq, 장비, 이벤트 내용, 조사 필요 확률(지금은 `-`), 상태(지금은 `-`).
- 행을 누르면 상세에 `생산라인 이벤트 API`의 Method, URL, 응답 JSON을 보여 주고 JSON 옆에 `복사` 버튼을 둡니다.

## 2단계 명세: 판정 Agent (Decisions)

**파일**: `openai_client.py`(OpenAI 호출)와 `watch.py`(감시·판정)를 새로 만들고 `server.py`에 아래 API를 추가합니다.

- `GET /api/config`: `has_key`(키 값은 반환 금지), `decisions_model`, `default_threshold`(0.5).
- `POST /api/watch/start`: 처음부터 재생하며 새 감시를 시작합니다. 응답 `{"watch": {...}}`. 이전 감시는 끝납니다.
- `POST /api/watch/stop` `{"watch_id"}`: 감시를 끝냅니다.
- `GET /api/watch/state`: 현재(또는 마지막) 감시, 판정 기록 `decisions: {seq: record}`.
- `POST /api/watch/decide` `{"watch_id","seq"}`: 이벤트를 Decisions로 판정합니다. `{"record","duplicate","watch"}`.
- `POST /api/decisions/test` `{"input"}`: 편집한 input으로 정확히 1회 호출합니다. 감시 기록은 바꾸지 않으며 감시가 끝난 뒤에도 가능합니다. input이 비었거나 2000자를 넘으면 400입니다.

감시 객체(`watch`): `watch_id`, `run_id`, `active`, `stop_reason`(`time_limit`·`user_stop`·`run_changed`·`restarted`), `elapsed`, `limit`(180).
판정 기록(`record`): `seq`, `status`, `probability`, `input`, `elapsed`, `decisions_api`(`request`: `method`, `endpoint`, `json` / `response`: `status`, `json`, `usage_omitted: true`). `status`는 `ok`·`http_error`·`network_error`·`refusal`·`format_error`·`no_key`·`skipped`. 응답의 `usage`는 기록에서 뺍니다.

**OpenAI 호출**: 표준 라이브러리 `urllib`만 씁니다. 테스트에서 가짜 응답을 끼울 수 있게 모듈 변수 `TRANSPORT`(함수 `TRANSPORT(endpoint, payload) -> (http_status, body)`)를 두고, 값이 있으면 실제 통신 대신 호출합니다. 서버를 켤 때 `OPENAI_API_KEY: found` 또는 `NOT FOUND`를 출력합니다(키 값 출력 금지).

**판정 요청**: question은 `type: predicate`, `name: needs_investigation`이고 `instructions`는 다음 문장 그대로입니다.

> 현재 이벤트에 새롭게 조사할 필요가 있는 품질 이상 징후가 있는가? 정상적인 공정 시작·종료 및 관리 범위 내의 측정값은 조사 대상으로 판단하지 않는다. 제공된 이벤트의 정보만 평가하고 미래 이벤트를 추측하지 않는다.

`input`은 세 줄 이상입니다. 첫 줄 `다음은 교육용 합성 생산라인 이벤트이다. 실제 공정 데이터가 아니다.`, 둘째 줄 `이벤트(JSON):`, 셋째 줄부터 해당 이벤트 JSON 전체(들여쓰기 2칸, 한글 그대로).

**서버가 지킬 규칙**
1. Decisions 호출은 동시에 1건, 호출 시작 간격은 최소 3초입니다(자동 판정과 테스트 합산).
2. 같은 감시 안에서 같은 seq는 한 번만 판정합니다. 두 번째 요청은 새 호출 없이 기존 기록을 `duplicate: true`로 돌려줍니다.
3. 감시는 시작 후 180초, 사용자 중지, 재생 run_id 변경, 새 감시 시작 중 하나로 끝납니다. 요청이 올 때와 호출 직전(대기 후)에 확인하며, 끝난 감시에는 새 호출 없이 `skipped`를 돌려줍니다. 이미 보낸 요청은 끝까지 갑니다.
4. 공개되지 않았거나 없는 seq는 400입니다.
5. 확률이 0이나 1이어도 그대로 저장합니다. 오류를 숫자로 바꾸지 않습니다.

**화면**: 1단계 `감시` 탭을 서버 감시로 바꿉니다.
- `감시 시작`은 `/api/watch/start`, `감시 중지`는 `/api/watch/stop`을 쓰고, 2초마다 새 이벤트를 가져와 한 번에 하나씩 `/api/watch/decide`로 판정을 요청합니다. 상태에는 서버가 알려 준 중지 사유를 한국어로 보여 줍니다.
- `조사 기준값` 숫자 입력칸(0~1, 기본 0.5). 확률이 기준값 이상인 완료 행에는 `조사 대상` 표시.
- 표의 확률·상태 열을 채웁니다. 상태: 판정 중, 대기, 완료, HTTP 오류, 네트워크 오류, 거부, 응답 형식 오류, API 키 없음, 미호출(감시 종료 후).
- 행 상세에 `OpenAI Decisions API`의 Request/Response를 `복사` 버튼과 함께 보여 줍니다.
- `Decisions 테스트`: 선택한 이벤트의 input을 담은 편집 가능한 입력칸과 버튼. 결과(상태, 확률, Request/Response)를 쌓아 보여 줍니다.
- 키가 없으면 `.env를 확인하세요`를 보여 줍니다.

**테스트**: `tests/test_flow.py`에 가짜 OpenAI(`TRANSPORT`)로 요청 형식, 확률 보존(0과 1 포함), 호출 간격·동시 1건, 중복 seq, 오류가 숫자로 바뀌지 않음, 감시 종료 뒤 `skipped`, 테스트 호출이 감시 기록을 바꾸지 않음, 키 값이 응답에 없음을 검증합니다. 시간 상수는 테스트에서 줄일 수 있게 둡니다.

## 3단계 명세: 조사 Agent

**파일**: `investigator.py`를 새로 만들고, `openai_client.py`에 Responses API 호출(모델 `gpt-5.6-luna`, 같은 `TRANSPORT` 방식)을 추가하고, `server.py`에 `POST /api/watch/investigate` `{"watch_id","seq","threshold"}`를 추가합니다. 응답 `{"record","duplicate","watch"}`.

**Context**: user 메시지에 판정에 쓴 Decisions input 전체, 판정 확률, 기준값, `이 이벤트(seq N)를 조사해 줘. 조회 도구는 seq N까지 공개된 자료만 돌려준다.`를 넣습니다.

**instructions**: `너는 반도체 생산라인의 교육용 합성 데이터를 조사하는 보조 Agent다. 먼저 필요한 자료를 조회 도구로 찾아본다. 조회하지 않은 내용은 쓰지 않는다. 도구는 조사 대상 이벤트까지 공개된 자료만 돌려준다. 이후 이벤트를 추측하지 않는다. 이벤트와 정비 기록만으로 원인을 확정하지 않는다. 확인할 가설과 추가 점검 사항으로 쓴다. 자료가 없으면 없다고 쓴다. 한국어로 짧게 '원인 가설', '근거(조회한 이벤트 seq와 정비 기록 ID)', '추가 확인 사항' 세 항목으로 답한다.`

**도구(읽기 전용 3개)**: `get_lot_history(lot_id)`, `get_events(from_seq, to_seq)`(포함 범위), `get_maintenance(equipment: EQ-A·EQ-B·MET·VIS·LINE)`. 새 HTTP 요청이 아니라 `sim.py`의 데이터 함수를 서버 안에서 직접 호출하며, run_id는 감시의 run_id, as_of_seq는 조사 대상 seq로 고정합니다. 도구 오류(잘못된 인자, 조사 대상 seq를 넘는 범위 등)는 예외 대신 `{"error": ...}`로 모델에게 돌려줍니다.

**루프**: 모델이 함수 호출을 하면 실행해 `function_call_output`으로 돌려주고 다시 호출합니다. 최대 6단계, 넘으면 `error`. 재시도는 없습니다.

**조사 기록(`record`)**: `seq`, `status`(`running`·`done`·`cancelled`·`error`), `threshold`, `answer`, `detail`, `steps`(모델 호출 수), `tools`(`name`, `args`, `summary`, `error`, `elapsed`), `evidence`(`event_seqs`, `maintenance_ids`), `elapsed`. `evidence`는 모델 문장이 아니라 서버가 실제 도구 결과에서 모은 목록입니다. 도구 요약 예: `이벤트 3건 (seq 1,2,3)`, `정비 기록 2건 (PM-001, PM-002)`. `GET /api/watch/state`에 `investigations: {seq: record}`를 추가합니다.

**서버가 지킬 규칙**
1. 판정이 끝난(`ok`) 이벤트 중 `probability >= 기준값`만 조사합니다. 아니면 409, 기준값이 0~1 숫자가 아니면 400이며 조사 기록을 만들지 않습니다.
2. 같은 감시 안에서 같은 seq는 한 번만 조사합니다. 진행 중이든 끝났든 새로 시작하지 않고 기존 기록을 `duplicate: true`로 돌려줍니다.
3. 조사 시작 전, 매 모델 호출 직전, 매 도구 호출 직전에 감시가 유효한지 확인합니다. 끝났으면 다음 호출 없이 `cancelled`와 사유를 남깁니다.

**화면**: 판정이 완료되고 확률이 기준값 이상이면 브라우저가 자동으로 조사를 요청합니다(같은 seq는 한 번). 조사 대상 행 중 아직 조사하지 않은 행에는 감시 중일 때 `조사` 버튼을 둡니다. 조사 중인 행 아래에 펼침 영역을 만들고 제목은 `seq N · 조사 중…` → `조사 결과`/`조사 중단`/`조사 오류`로 바뀝니다. 안에 최종 답변, `조회한 근거 · 이벤트 seq: ... · 정비 기록 ID: ...`(없으면 `없음`), `호출한 도구 N건 · 모델 호출 N회 · 걸린 초`, 도구마다 `이름 → 요약`과 인자를 보여 줍니다.

**테스트**: 기준값 미만·판정 전 이벤트의 조사 거부(Agent 호출 없음), 도구 사용과 evidence 집계와 중복 방지, context에 Decisions input이 그대로 들어감, 조사 도중 감시가 끝나면 다음 호출 전에 멈춤, 도구의 범위와 오류 처리.
