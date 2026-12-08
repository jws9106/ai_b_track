"""감시와 Decisions 판정 (API_GUIDE.md 2부 2단계).

- 감시는 시작 후 LIMIT초, 사용자 중지, 재생 run_id 변경, 새 감시 시작 중 하나로 끝난다.
- Decisions 호출은 동시에 1건, 호출 시작 간격은 최소 MIN_INTERVAL초(자동 판정과 테스트 합산).
- 같은 감시 안에서 같은 seq는 한 번만 판정한다. 끝난 감시에는 새 호출 없이 skipped를 남긴다.
- 자동 재시도는 없다. 이미 보낸 요청은 끝까지 간다.
시간 상수(LIMIT, MIN_INTERVAL)와 clock은 테스트에서 바꿀 수 있다.
"""
import copy
import json
import threading
import time
import uuid

import openai_client
from sim import PLAYBACK, TIMELINE

LIMIT = 180
MIN_INTERVAL = 3.0
TEST_INPUT_MAX = 2000
DEFAULT_THRESHOLD = 0.5
QUESTION_NAME = 'needs_investigation'
INSTRUCTIONS = ('현재 이벤트에 새롭게 조사할 필요가 있는 품질 이상 징후가 있는가? '
                '정상적인 공정 시작·종료 및 관리 범위 내의 측정값은 조사 대상으로 판단하지 않는다. '
                '제공된 이벤트의 정보만 평가하고 미래 이벤트를 추측하지 않는다.')
clock = time.perf_counter   # monotonic이면서 Windows에서도 해상도가 높다(monotonic은 약 15ms 단위)


def build_input(event):
    return ('다음은 교육용 합성 생산라인 이벤트이다. 실제 공정 데이터가 아니다.\n'
            '이벤트(JSON):\n' + json.dumps(event, ensure_ascii=False, indent=2))


def _timed(text):
    """Decisions 1회 호출. (결과, 걸린 초) — 간격 대기 시간은 포함하지 않는다."""
    t0 = clock()
    result = openai_client.decide(text, QUESTION_NAME, INSTRUCTIONS)
    return result, clock() - t0


class Gate:
    """Decisions 호출 관문: 동시에 1건, 호출 시작 간격 최소 MIN_INTERVAL초."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last_start = None

    def call(self, fn, still_ok=lambda: True):
        """차례가 오고 간격이 지나면 still_ok()를 확인한 뒤 fn()을 호출한다. 확인 실패면 None."""
        with self.lock:
            while self.last_start is not None:   # sleep이 조금 일찍 깨어나도 간격을 지킨다
                wait = self.last_start + MIN_INTERVAL - clock()
                if wait <= 0:
                    break
                time.sleep(wait)
            if not still_ok():
                return None
            self.last_start = clock()
            return fn()


GATE = Gate()


class Watch:
    def __init__(self, run_id):
        self.watch_id = uuid.uuid4().hex
        self.run_id = run_id
        self.started = clock()
        self.ended = None
        self.stop_reason = None
        self.decisions = {}       # seq → record
        self.inflight = {}        # seq → threading.Event (판정 진행 중)
        self.investigations = {}  # seq → 조사 기록 (investigator.py가 채운다)

    @property
    def active(self):
        return self.ended is None

    def end(self, reason, at=None):
        if self.active:
            self.ended = clock() if at is None else at
            self.stop_reason = reason

    def check(self):
        """끝날 조건을 확인해 반영한다. 활성이면 True."""
        if self.active:
            if clock() - self.started >= LIMIT:
                self.end('time_limit', at=self.started + LIMIT)
            elif PLAYBACK.run_id != self.run_id:
                self.end('run_changed')
        return self.active

    def public(self):
        end = self.ended if self.ended is not None else clock()
        return {'watch_id': self.watch_id, 'run_id': self.run_id, 'active': self.active,
                'stop_reason': self.stop_reason, 'elapsed': round(min(LIMIT, end - self.started), 1),
                'limit': LIMIT}


class Watcher:
    def __init__(self):
        self.lock = threading.RLock()
        self.current = None

    def _get(self, watch_id):
        """현재 감시를 돌려준다. 다른(이전·모르는) watch_id는 409."""
        if not isinstance(watch_id, str) or not watch_id:
            raise ValueError('watch_id가 필요합니다.')
        if self.current is None or self.current.watch_id != watch_id:
            raise LookupError('현재 감시가 아닙니다. 새 감시의 watch_id를 사용하세요.')
        return self.current

    def start(self):
        with self.lock:
            if self.current is not None:
                self.current.check()
                self.current.end('restarted')
            status = PLAYBACK.reset(play=True)
            self.current = Watch(status['run_id'])
            return {'watch': self.current.public()}

    def stop(self, watch_id):
        with self.lock:
            w = self._get(watch_id)
            if w.check():
                w.end('user_stop')
            return {'watch': w.public()}

    def state(self):
        with self.lock:
            w = self.current
            if w is None:
                return {'watch': None, 'decisions': {}, 'investigations': {}}
            w.check()
            # 진행 중인 조사 기록은 다른 스레드가 고치므로 잠금 안에서 복사해 내보낸다.
            return {'watch': w.public(),
                    'decisions': {str(s): r for s, r in sorted(w.decisions.items())},
                    'investigations': {str(s): copy.deepcopy(r) for s, r in sorted(w.investigations.items())}}

    def decide(self, watch_id, seq):
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise ValueError('seq는 정수입니다.')
        with self.lock:
            w = self._get(watch_id)
            if seq in w.decisions:
                return {'record': w.decisions[seq], 'duplicate': True, 'watch': w.public()}
            pending = w.inflight.get(seq)
            if pending is None:
                if not 1 <= seq <= len(TIMELINE):
                    raise ValueError('없는 seq입니다.')
                if w.check():
                    if PLAYBACK.status()['released_count'] < seq:
                        raise ValueError('아직 공개되지 않은 seq입니다.')
                else:
                    rec = self._skipped(w, seq)
                    return {'record': rec, 'duplicate': False, 'watch': w.public()}
                pending = w.inflight[seq] = threading.Event()
                owner = True
            else:
                owner = False
        if not owner:  # 같은 seq를 이미 판정 중: 새 호출 없이 끝나기를 기다렸다가 그 기록을 돌려준다
            pending.wait()
            with self.lock:
                return {'record': w.decisions[seq], 'duplicate': True, 'watch': w.public()}
        try:
            event = next(e for e in TIMELINE if e['seq'] == seq)
            text = build_input(dict(event))

            def still_ok():
                with self.lock:
                    return w.check()

            result = GATE.call(lambda: _timed(text), still_ok) if openai_client.has_key() else _timed(text)
            with self.lock:
                if result is None:  # 대기하는 동안 감시가 끝남
                    rec = self._skipped(w, seq, text)
                else:
                    rec = self._record(seq, text, *result)
                    w.decisions[seq] = rec
                return {'record': rec, 'duplicate': False, 'watch': w.public()}
        finally:
            with self.lock:
                w.inflight.pop(seq, None)
            pending.set()

    @staticmethod
    def _record(seq, text, result, elapsed):
        return {'seq': seq, 'status': result['status'], 'probability': result['probability'],
                'error': result['error'], 'input': text, 'elapsed': round(elapsed, 2),
                'decisions_api': result['decisions_api']}

    def _skipped(self, w, seq, text=None):
        if text is None:
            event = next(e for e in TIMELINE if e['seq'] == seq)
            text = build_input(dict(event))
        rec = {'seq': seq, 'status': 'skipped', 'probability': None,
               'error': '감시가 끝나 호출하지 않았습니다.', 'input': text, 'elapsed': 0,
               'decisions_api': None}
        w.decisions[seq] = rec
        return rec


WATCHER = Watcher()


def test_decision(text):
    """편집한 input으로 정확히 1회 호출한다. 감시 기록은 바꾸지 않는다."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('input이 비어 있습니다.')
    if len(text) > TEST_INPUT_MAX:
        raise ValueError(f'input은 {TEST_INPUT_MAX}자 이하입니다.')
    result = GATE.call(lambda: _timed(text)) if openai_client.has_key() else _timed(text)
    return {'record': Watcher._record(None, text, *result)}
