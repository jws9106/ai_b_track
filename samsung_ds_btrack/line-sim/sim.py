"""합성 생산라인 데이터와 재생 상태. Python 표준 라이브러리만 사용한다.

server.py(HTTP)가 쓴다. 6교시에 추가하는 감시·조사 코드도 이 모듈의 데이터와 재생 상태를 함께 쓴다.
timeline.json과 maintenance.json의 값은 바꾸지 않는다.
"""
import json
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TIMELINE = json.loads((ROOT / 'timeline.json').read_text(encoding='utf-8-sig'))
MAINTENANCE = json.loads((ROOT / 'maintenance.json').read_text(encoding='utf-8-sig'))
assert [e['seq'] for e in TIMELINE] == list(range(1, len(TIMELINE) + 1))
assert [e['t'] for e in TIMELINE] == sorted(e['t'] for e in TIMELINE)
DURATION = max(e['t'] for e in TIMELINE)
EQUIPMENT = ('EQ-A', 'EQ-B', 'MET', 'VIS', 'LINE')


class Playback:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self, play=False):
        with self.lock:
            self.run_id = uuid.uuid4().hex
            self.offset = 0.0
            self.started = time.monotonic() if play else None
            return self.status()

    def seconds(self):
        return min(DURATION, self.offset + (time.monotonic() - self.started if self.started else 0))

    def status(self):
        with self.lock:
            sec = self.seconds()
            count = sum(e['t'] <= sec for e in TIMELINE)
            return {'schema_version': 1, 'synthetic': True, 'run_id': self.run_id,
                    'sim_seconds': round(sec, 1), 'duration': DURATION,
                    'released_count': count, 'as_of_seq': count,
                    'playing': self.started is not None and sec < DURATION,
                    'complete': sec >= DURATION}

    def control(self, action, payload):
        with self.lock:
            if action == 'reset':
                return self.reset(play=payload.get('play') is True)
            if action == 'play':
                if self.started is None and self.offset < DURATION:
                    self.started = time.monotonic()
            elif action == 'pause':
                self.offset = self.seconds()
                self.started = None
            elif action == 'advance':
                target = payload.get('to', DURATION)
                if isinstance(target, bool) or not isinstance(target, (int, float)) or not 0 <= target <= DURATION:
                    raise ValueError('to는 0~180 사이의 초입니다.')
                if target < self.seconds():
                    raise ValueError('뒤로 이동하려면 처음부터 버튼을 누르세요.')
                self.offset = float(target)
                self.started = None
            else:
                raise ValueError('지원하지 않는 명령입니다.')
            return self.status()

    def snapshot(self, params):
        """params: parse_qs 형태({'run_id': [..], 'as_of_seq': [..]}). 오류는 LookupError(409)/ValueError(400)."""
        with self.lock:
            status = self.status()
            requested_run = params.get('run_id', [self.run_id])[0]
            if requested_run != self.run_id:
                raise LookupError('재생이 바뀌었습니다. 이전 실행의 결과는 사용하지 않습니다.')
            cutoff = int(params.get('as_of_seq', [status['as_of_seq']])[0])
            if not 0 <= cutoff <= status['as_of_seq']:
                raise ValueError('아직 공개되지 않은 시점입니다.')
            status['as_of_seq'] = cutoff
            return status, [dict(e) for e in TIMELINE if e['seq'] <= cutoff]


PLAYBACK = Playback()


def lot_payload(status, events, lot_id='LOT-001'):
    if lot_id != 'LOT-001':
        raise KeyError(lot_id)
    related = [e for e in events if e.get('lot_id') == 'LOT-001']
    route = []
    for e in related:
        item = {'equipment': e['equipment'], 'chamber': e.get('chamber')}
        if e['equipment'] != 'LINE' and item not in route:
            route.append(item)
    current = related[-1]['equipment'] if related else '미투입'
    if related and related[-1]['seq'] == len(TIMELINE):
        current = '라인 통과 완료'
    return {**status, 'lot_id': 'LOT-001', 'route': route,
            'current_location': current, 'events': related}


def maintenance_payload(status, equipment):
    if equipment not in EQUIPMENT:
        raise ValueError('equipment는 EQ-A, EQ-B, MET, VIS, LINE 중 하나입니다.')
    return {**status, 'records': [r for r in MAINTENANCE if r['equipment'] == equipment]}
