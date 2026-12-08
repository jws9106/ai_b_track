"""조사 Agent (API_GUIDE.md 2부 3단계).

판정이 끝나고(ok) 확률이 기준값 이상인 이벤트를 Responses API(gpt-5.6-luna)와 읽기 전용 도구 3개로 조사한다.
- 도구는 새 HTTP 요청 없이 sim.py의 데이터 함수를 직접 부르며, run_id는 감시의 run_id,
  as_of_seq는 조사 대상 seq로 고정한다. 도구 오류는 예외 대신 {"error": ...}로 모델에 돌려준다.
- 같은 감시 안에서 같은 seq는 한 번만 조사한다(진행 중이든 끝났든 기존 기록을 돌려준다).
- 조사 시작 전, 매 모델 호출 직전, 매 도구 호출 직전에 감시가 유효한지 확인하고, 끝났으면 cancelled로 멈춘다.
- 최대 MAX_STEPS번 모델을 호출한다. 자동 재시도는 없다.
- evidence는 모델 문장이 아니라 서버가 실제 도구 결과에서 모은 목록이다.
"""
import json

import openai_client
import sim
import watch
from sim import PLAYBACK

MAX_STEPS = 6
INSTRUCTIONS = ("너는 반도체 생산라인의 교육용 합성 데이터를 조사하는 보조 Agent다. 먼저 필요한 자료를 조회 도구로 찾아본다. "
                "조회하지 않은 내용은 쓰지 않는다. 도구는 조사 대상 이벤트까지 공개된 자료만 돌려준다. "
                "이후 이벤트를 추측하지 않는다. 이벤트와 정비 기록만으로 원인을 확정하지 않는다. "
                "확인할 가설과 추가 점검 사항으로 쓴다. 자료가 없으면 없다고 쓴다. "
                "한국어로 짧게 '원인 가설', '근거(조회한 이벤트 seq와 정비 기록 ID)', '추가 확인 사항' 세 항목으로 답한다.")

TOOLS = [
    {'type': 'function', 'name': 'get_lot_history',
     'description': 'Lot의 공정 경로(장비·챔버), 현재 위치, 관련 이벤트를 조회한다. 조사 대상 이벤트까지 공개된 자료만 돌려준다.',
     'parameters': {'type': 'object', 'properties': {'lot_id': {'type': 'string', 'description': '예: LOT-001'}},
                    'required': ['lot_id'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'get_events',
     'description': 'seq 범위(from_seq~to_seq, 양끝 포함)의 이벤트를 조회한다. to_seq는 조사 대상 seq를 넘을 수 없다.',
     'parameters': {'type': 'object', 'properties': {'from_seq': {'type': 'integer'}, 'to_seq': {'type': 'integer'}},
                    'required': ['from_seq', 'to_seq'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'get_maintenance',
     'description': '장비의 정비 기록을 조회한다. 모두 Lot 투입 전의 과거 기록이다.',
     'parameters': {'type': 'object', 'properties': {'equipment': {'type': 'string', 'enum': list(sim.EQUIPMENT)}},
                    'required': ['equipment'], 'additionalProperties': False}},
]

REASON_KO = {'time_limit': '180초 경과', 'user_stop': '사용자 중지', 'run_changed': '재생이 바뀜', 'restarted': '새 감시 시작'}


def _int(args, name):
    v = args.get(name)
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f'{name}는 정수입니다.')
    return v


def _seq_summary(seqs):
    return f'이벤트 {len(seqs)}건' + (f" (seq {','.join(map(str, seqs))})" if seqs else '')


def run_tool(name, arguments, run_id, as_of_seq):
    """도구 1회 실행. (result, summary, error, event_seqs, maintenance_ids). 예외를 던지지 않는다."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
        if not isinstance(args, dict):
            raise ValueError('인자는 JSON 객체입니다.')
        status, events = PLAYBACK.snapshot({'run_id': [run_id], 'as_of_seq': [str(as_of_seq)]})
        if name == 'get_lot_history':
            lot_id = args.get('lot_id')
            if not isinstance(lot_id, str):
                raise ValueError('lot_id는 문자열입니다.')
            try:
                lot = sim.lot_payload(status, events, lot_id)
            except KeyError:
                raise ValueError(f'{lot_id}: 없는 Lot입니다. LOT-001만 있습니다.') from None
            seqs = [e['seq'] for e in lot['events']]
            result = {k: lot[k] for k in ('lot_id', 'route', 'current_location', 'events', 'as_of_seq')}
            return result, f"{lot['lot_id']} 이력 · {_seq_summary(seqs)}", None, seqs, []
        if name == 'get_events':
            lo, hi = _int(args, 'from_seq'), _int(args, 'to_seq')
            if lo < 1 or lo > hi:
                raise ValueError('from_seq는 1 이상이고 to_seq 이하여야 합니다.')
            if hi > as_of_seq:
                raise ValueError(f'조사 대상 seq {as_of_seq}를 넘는 범위는 조회할 수 없습니다.')
            found = [e for e in events if lo <= e['seq'] <= hi]
            seqs = [e['seq'] for e in found]
            return {'as_of_seq': as_of_seq, 'events': found}, _seq_summary(seqs), None, seqs, []
        if name == 'get_maintenance':
            equipment = args.get('equipment')
            if not isinstance(equipment, str):
                raise ValueError('equipment는 문자열입니다.')
            records = sim.maintenance_payload(status, equipment)['records']
            ids = [r['id'] for r in records]
            summary = f'정비 기록 {len(ids)}건' + (f" ({', '.join(ids)})" if ids else '')
            return {'equipment': equipment, 'records': records}, summary, None, [], ids
        raise ValueError(f'없는 도구입니다: {name}')
    except LookupError:
        msg = '재생이 바뀌어 조회할 수 없습니다.'
    except (ValueError, TypeError) as exc:
        msg = str(exc) or '잘못된 인자입니다.'
    return {'error': msg}, f'오류: {msg}', msg, [], []


def build_context(decision, threshold):
    seq = decision['seq']
    return (f"{decision['input']}\n\n"
            f"판정 확률(needs_investigation): {decision['probability']}\n"
            f"조사 기준값: {threshold}\n"
            f"이 이벤트(seq {seq})를 조사해 줘. 조회 도구는 seq {seq}까지 공개된 자료만 돌려준다.")


def _answer_text(output):
    texts, refused = [], False
    for item in output:
        if isinstance(item, dict) and item.get('type') == 'message':
            for part in item.get('content') or []:
                if isinstance(part, dict) and part.get('type') == 'output_text' and isinstance(part.get('text'), str):
                    texts.append(part['text'])
                elif isinstance(part, dict) and part.get('type') == 'refusal':
                    refused = True
    return '\n'.join(texts).strip(), refused


def investigate(watcher, watch_id, seq, threshold):
    """POST /api/watch/investigate. {'record', 'duplicate', 'watch'}. 400/409는 ValueError/LookupError."""
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise ValueError('threshold는 0~1 사이 숫자입니다.')
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise ValueError('seq는 정수입니다.')
    with watcher.lock:
        w = watcher._get(watch_id)
        if seq in w.investigations:
            return {'record': copy_record(w.investigations[seq]), 'duplicate': True, 'watch': w.public()}
        decision = w.decisions.get(seq)
        if decision is None or decision['status'] != 'ok':
            raise LookupError(f'seq {seq}는 판정이 완료되지 않아 조사할 수 없습니다.')
        if decision['probability'] < threshold:
            raise LookupError(f"seq {seq}의 확률 {decision['probability']}이 기준값 {threshold}보다 낮습니다.")
        rec = {'seq': seq, 'status': 'running', 'threshold': threshold, 'probability': decision['probability'],
               'answer': None, 'detail': None, 'steps': 0, 'tools': [],
               'evidence': {'event_seqs': [], 'maintenance_ids': []}, 'elapsed': 0}
        w.investigations[seq] = rec
        context = build_context(decision, threshold)
    t0 = watch.clock()
    try:
        _run(watcher, w, rec, context)
    except Exception as exc:  # 예상하지 못한 오류도 running으로 남기지 않는다
        with watcher.lock:
            rec.update(status='error', detail=f'서버 오류: {type(exc).__name__}')
    finally:
        with watcher.lock:
            rec['elapsed'] = round(watch.clock() - t0, 2)
    with watcher.lock:
        return {'record': copy_record(rec), 'duplicate': False, 'watch': w.public()}


def copy_record(rec):
    return json.loads(json.dumps(rec, ensure_ascii=False))


def _alive(watcher, w, rec, where):
    """감시가 유효하면 True. 끝났으면 기록을 cancelled로 바꾸고 False."""
    with watcher.lock:
        if w.check():
            return True
        reason = REASON_KO.get(w.stop_reason, w.stop_reason)
        rec.update(status='cancelled', detail=f'감시가 끝나 {where} 전에 멈췄습니다 ({reason}).')
        return False


def _run(watcher, w, rec, context):
    seq = rec['seq']
    if not _alive(watcher, w, rec, '조사 시작'):
        return
    items = [{'role': 'user', 'content': context}]
    event_seqs, maint_ids = set(), set()
    for _ in range(MAX_STEPS):
        if not _alive(watcher, w, rec, '모델 호출'):
            return
        res = openai_client.respond(INSTRUCTIONS, items, TOOLS)
        with watcher.lock:
            rec['steps'] += 1
        if res['status'] != 'ok':
            with watcher.lock:
                rec.update(status='error', detail=f"Responses API {res['status']}: {res['error']}")
            return
        output = res['output']
        calls = [o for o in output if isinstance(o, dict) and o.get('type') == 'function_call']
        if not calls:
            text, refused = _answer_text(output)
            with watcher.lock:
                if text:
                    rec.update(status='done', answer=text)
                else:
                    rec.update(status='error', detail='모델이 답변을 거부했습니다.' if refused else '응답에 답변 문장이 없습니다.')
            return
        items.extend(output)  # 모델 출력은 그대로 이어 붙인다
        for call in calls:
            if not _alive(watcher, w, rec, '도구 호출'):
                return
            name, arguments = call.get('name'), call.get('arguments')
            t0 = watch.clock()
            result, summary, error, seqs, ids = run_tool(name, arguments, w.run_id, seq)
            try:
                shown_args = json.loads(arguments) if isinstance(arguments, str) else arguments
            except ValueError:
                shown_args = arguments
            event_seqs.update(seqs)
            maint_ids.update(ids)
            with watcher.lock:
                rec['tools'].append({'name': name, 'args': shown_args, 'summary': summary, 'error': error,
                                     'elapsed': round(watch.clock() - t0, 3)})
                rec['evidence'] = {'event_seqs': sorted(event_seqs), 'maintenance_ids': sorted(maint_ids)}
            items.append({'type': 'function_call_output', 'call_id': call.get('call_id'),
                          'output': json.dumps(result, ensure_ascii=False)})
    with watcher.lock:
        rec.update(status='error', detail=f'모델 호출이 {MAX_STEPS}단계를 넘어 멈췄습니다.')
