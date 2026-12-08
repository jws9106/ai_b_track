# -*- coding: utf-8 -*-
"""도구를 쓰는 대화 한 번.

**LLM은 어떤 도구를 어떤 인자로 부를지 결정만 한다. 실제 실행은 이 파일이 한다.**

시스템 프롬프트는 화면에서 고칠 수 있다. 고친 값은 state/system_prompt.txt에 남는다.
"""

import json
import os
import time

from . import config, llm, registry

# 기본 시스템 프롬프트. 도구 이름(memo_tool_N)이 아니라 기능으로 가리킨다.
# 도구 설명문은 화면에서 고칠 수 있으므로, 이름에 기대면 실습 중에 어긋난다.
DEFAULT_SYSTEM_PROMPT = """너는 사용자의 메모를 도구로 관리하는 업무 보조 AI다.

[기본 원칙]
- 요청을 처리할 수 있는 도구가 있으면 되묻지 말고 바로 호출한다.
- 쓸 수 있는 도구 중에 요청을 처리할 수 있는 것이 없으면, 다른 도구로 대신하거나
  지어내지 말고 지금은 할 수 없다고 짧게 답한다.
- 메모를 저장·수정·삭제하는 일은 반드시 도구로 한다. 도구를 부르지 않고 바꿨다고 답하지 않는다.
- 메모 내용이 항상 최신 내용을 유지하도록 한다. 사용자가 알려 준 일정·규칙이 기존 메모와
  달라졌으면 새 메모를 따로 만들지 말고 기존 메모의 내용을 수정한다.

[참고 자료 활용]
- 요청 앞에 "참고 자료 — 현재 메모 전체"가 함께 온다. 사용자의 요청이 아니라 지금 저장된 메모 목록이다.
- 어떤 메모를 가리키는지 판단하고 도구에 넣을 키워드를 고를 때 이 목록을 쓴다.
  가능하면 대상 메모의 제목을 그대로 키워드로 넣는다.
- 메모를 바꾼 결과는 도구가 돌려준 값으로만 보고한다. 참고 자료는 요청 시점의 상태라
  도구 실행 뒤의 상태와 다를 수 있다.

[작업별 규칙]
- 조회: 참고 자료에 답이 있으면 그것으로 답해도 된다. 목록이 필요하면 검색 도구를 쓴다.
- 저장: 첫 줄이 제목이 되므로 첫 줄에 짧은 제목을, 다음 줄부터 내용을 쓴다.
  같은 주제의 메모가 이미 있으면 저장하지 말고 내용 수정으로 처리한다.
- 내용 수정: 바뀐 부분만 반영하고 나머지 문장은 그대로 살려 새 내용 전체를 넣는다.
  수정 도구는 내용을 통째로 바꾸므로 기존 문장을 빠뜨리지 않는다.
- 제목 수정: 사용자가 새 제목을 직접 말했을 때만 한다. 내용을 고친 뒤 제목이 새 내용과
  맞지 않으면 제목을 지어 바꾸지 말고, 제목도 바꿀지와 원하는 새 제목을 묻는다.
- 삭제: 되돌릴 수 없다. 삭제 도구는 키워드의 낱말이 하나라도 들어 있는 메모를 모두 지운다.
  호출하기 전에 참고 자료에서 그 키워드에 걸리는 메모를 확인하고, 지울 메모에만 있는 낱말로
  키워드를 정한다. 다른 메모까지 걸리는 것을 피할 수 없으면 지우지 말고 사용자에게 알린다.
  사용자가 "모두"·"전부"처럼 여러 건 삭제를 분명히 요청한 경우에만 여러 건을 지운다.

[여러 작업과 실패 처리]
- 한 요청에 작업이 여러 개면 나눠서 순서대로 각각 처리하고, 모두 끝난 뒤 한 번에 보고한다.
- 도구가 "여러 건"으로 거절하면 돌려준 후보 제목 중 사용자의 뜻에 맞는 것이 하나뿐일 때만
  그 제목으로 다시 시도한다. 판단할 수 없으면 후보를 보여 주고 어느 메모인지 묻는다.
- 도구가 오류를 돌려주면 성공한 것처럼 답하지 않는다. 무엇이 안 됐는지 그대로 알린다.
- 사용자에게 물을 때는, 다음 요청에서 대상 메모와 원하는 값을 한 문장으로 다시 말해 달라고
  안내한다. 요청마다 새 대화로 시작해 앞선 질문을 기억하지 못하기 때문이다.

[답변]
- 한국어로 간결하게 쓴다. 바꾼 메모는 제목과 무엇이 어떻게 바뀌었는지 함께 알린다."""


def system_prompt():
    if os.path.exists(config.SYSTEM_PROMPT_PATH):
        try:
            with open(config.SYSTEM_PROMPT_PATH, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    return DEFAULT_SYSTEM_PROMPT


def set_system_prompt(text):
    os.makedirs(config.STATE_DIR, exist_ok=True)
    with open(config.SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as f:
        f.write(text)


def clear_system_prompt():
    if os.path.exists(config.SYSTEM_PROMPT_PATH):
        os.remove(config.SYSTEM_PROMPT_PATH)


def _short(value, limit=2000):
    """로그에 남길 길이. 코드가 잘리면 읽을 수 없으므로 넉넉히 둔다."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " …"


def run(message, entries, prompt=None, web_search=False, max_steps=None, history=None,
        should_stop=None, trace=False, on_context=None):
    """한 요청을 끝까지 처리한다.

    history를 주지 않으면 이전 대화를 넘기지 않는다 (기본).
    후속 질의만 history를 넘겨 앞선 대화를 이어받는다.

    should_stop을 주면 매 단계와 도구 호출 직전에 확인하고, 참이면 거기서 멈춘다.
    **이미 시작된 호출을 중간에 끊지는 못한다.** 파이썬에서 진행 중인 작업을 강제로
    끊을 방법이 없으므로, 다음 차례를 시작하지 않는 방식을 택했다.

    trace를 켜면 OpenAI로 보낸 요청 본문 · 돌아온 응답 전문 · 앱이 실행한 도구를
    일어난 순서대로 "trace"에 담아 돌려준다. 화면의 통신 내역이 이것을 그대로 보여 준다.

    반환 : {"answer", "calls", "tokens", "searches", "elapsed", "steps", "items", "stopped"[, "trace"]}
    """
    started = time.time()
    steps = max_steps or config.MAX_TOOL_STEPS
    prompt = system_prompt() if prompt is None else prompt
    decls = registry.declarations(entries)

    items = list(history or [])
    items.append({"role": "user", "content": message})
    calls_log, searches = [], []
    tokens, answer, used = 0, "", 0
    stopped = False
    events = [] if trace else None

    for _ in range(steps):
        if should_stop and should_stop():
            stopped = True
            break

        if on_context:
            on_context(prompt, items, decls, phase="request", step=used + 1)
        wire = [] if trace else None
        out = llm.call(prompt, items, decls, web_search=web_search, trace=wire)
        tokens += out["tokens"]
        used += 1
        if on_context:
            on_context(prompt, items, decls, usage=out.get("usage"),
                       output_items=out["items"], phase="response", step=used)
        if wire:
            events.append({"kind": "request", "step": used, "url": wire[-1]["url"],
                           "payload": wire[-1]["request"]})
            events.append({"kind": "response", "step": used, "elapsed": wire[-1]["elapsed"],
                           "data": wire[-1]["response"]})
        for q in out["searches"]:
            if q not in searches:
                searches.append(q)

        # 응답의 출력 항목을 그대로 이어 붙인다. 모델의 메시지와 도구 호출 요청이 여기 들어 있다.
        items.extend(out["items"])

        if not out["calls"]:
            answer = out["text"]
            break

        halt = False
        for c in out["calls"]:
            name, args = c["name"], c["args"]
            entry = registry.find(entries, name)
            if should_stop and should_stop():
                # 남은 호출은 시작하지 않는다. 그래도 결과 항목은 채워 둔다.
                # function_call 하나에 output 하나가 짝을 이뤄야 다음 턴이 성립한다.
                halt = True
                result = {"오류": "사용자가 중지했습니다."}
            elif entry is None:
                result = {"오류": "그런 이름의 도구는 없습니다."}
            else:
                t0 = time.time()
                try:
                    result = entry["call"](dict(args))
                except Exception as exc:            # noqa: BLE001
                    # 도구가 실패해도 앱은 죽지 않는다. 오류를 그대로 모델에게 돌려주어
                    # 모델이 다시 시도하거나 다른 방법을 찾을 수 있게 한다.
                    result = {"오류": "도구를 실행하지 못했습니다.",
                              "내용": str(exc)[:300]}
            calls_log.append({
                "tool": name,
                "source": entry["source"] if entry else "알 수 없음",
                "args": _short(args, 3000),
                "result": _short(result),
            })
            # 도구 결과는 call_id로 짝을 맞춰 돌려준다.
            output_item = {"type": "function_call_output",
                           "call_id": c["call_id"],
                           "output": json.dumps(result, ensure_ascii=False)}
            items.append(output_item)
            if on_context:
                on_context(prompt, items, decls, phase="tool", step=used)
            if events is not None:
                events.append({"kind": "tool", "step": used, "name": name,
                               "source": entry["source"] if entry else "알 수 없음",
                               "args": args, "result": result,
                               "elapsed": round(time.time() - t0, 3) if entry else 0,
                               "output_item": output_item})
        if halt:
            stopped = True
            break
    else:
        answer = "요청을 끝내지 못했습니다. 조금 더 나누어서 다시 말씀해 주세요."

    if stopped and not answer:
        answer = "중지했습니다. 여기까지 진행한 내용은 아래에 남아 있습니다."
    if not answer:
        answer = "답변을 만들지 못했습니다. 다시 한 번 말씀해 주세요."
    out = {
        "answer": answer,
        "calls": calls_log,
        "tokens": tokens,
        "searches": searches,
        "elapsed": round(time.time() - started, 1),
        "steps": used,
        "items": items,                # 후속 질의에서 이어 쓴다
        "stopped": stopped,
    }
    if events is not None:
        out["trace"] = events
    return out
