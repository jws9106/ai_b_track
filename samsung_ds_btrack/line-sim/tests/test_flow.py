"""모의 생산라인 서버 테스트. 실제 API·키는 쓰지 않는다.

실행: python -m unittest discover -s tests -v   (line-sim 폴더에서)
"""
import copy
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import investigator  # noqa: E402
import openai_client  # noqa: E402
import server  # noqa: E402
import sim  # noqa: E402
import watch  # noqa: E402

SECRET = 'sk-test-SECRET-should-never-appear'


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        sim.PLAYBACK.reset()

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {'Content-Type': 'application/json'}
        h.update(headers or {})
        r = urllib.request.Request('http://127.0.0.1:%d%s' % (self.port, path), data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())


class LineTest(Base):
    def test_initial_state_has_only_seq_1(self):
        _, d = self.req('GET', '/api/events?since=0')
        self.assertEqual([e['seq'] for e in d['events']], [1])
        self.assertFalse(d['playing'])

    def test_advance_reveals_events_in_order(self):
        _, d = self.req('POST', '/api/advance', {'to': 60})
        self.assertEqual(d['released_count'], 7)
        _, d = self.req('GET', '/api/events?since=0')
        self.assertEqual([e['seq'] for e in d['events']], list(range(1, 8)))
        _, d = self.req('GET', '/api/events?since=5')
        self.assertEqual([e['seq'] for e in d['events']], [6, 7])

    def test_as_of_seq_pins_the_view(self):
        self.req('POST', '/api/advance', {'to': 180})
        _, d = self.req('GET', '/api/events?since=0&as_of_seq=7')
        self.assertEqual(len(d['events']), 7)

    def test_lot_and_maintenance(self):
        self.req('POST', '/api/advance', {'to': 60})
        _, lot = self.req('GET', '/api/lot/LOT-001')
        self.assertEqual(lot['lot_id'], 'LOT-001')
        _, m = self.req('GET', '/api/maintenance?equipment=EQ-A')
        self.assertTrue(m['records'])

    def test_old_run_id_is_409_and_bad_args_are_400(self):
        _, d = self.req('GET', '/api/status')
        old = d['run_id']
        self.req('POST', '/api/reset', {})
        self.assertEqual(self.req('GET', '/api/events?run_id=' + old)[0], 409)
        self.assertEqual(self.req('GET', '/api/events?as_of_seq=99')[0], 400)
        self.assertEqual(self.req('GET', '/api/events?since=abc')[0], 400)
        self.assertEqual(self.req('GET', '/api/nothing')[0], 404)

    def test_advance_cannot_go_backwards(self):
        self.req('POST', '/api/advance', {'to': 60})
        self.assertEqual(self.req('POST', '/api/advance', {'to': 10})[0], 400)


class SecurityTest(Base):
    def test_env_and_source_not_served(self):
        for path in ('/.env', '/server.py', '/static/../.env', '/sim.py'):
            code, _ = self.req('GET', path)
            self.assertEqual(code, 404, path)

    def test_foreign_origin_rejected(self):
        code, _ = self.req('POST', '/api/reset', {}, headers={'Origin': 'http://evil.example'})
        self.assertEqual(code, 403)


class FakeOpenAI:
    """openai_client.TRANSPORT 자리에 끼우는 가짜. 호출 시각·동시 호출 수를 기록한다."""

    def __init__(self, replies=None, delay=0.0):
        self.replies = list(replies or [])   # Decisions 응답: 확률 숫자 · (status, body) · 예외
        self.agent = []                      # Responses 응답: output 리스트 · (status, body) · 예외 · 함수(payload)
        self.delay = delay
        self.calls = []
        self.lock = threading.Lock()
        self.running = 0
        self.max_running = 0

    def agent_calls(self):
        return [c for c in self.calls if c['endpoint'].endswith('/responses')]

    def __call__(self, endpoint, payload):
        if endpoint.endswith('/responses'):
            with self.lock:
                self.calls.append({'endpoint': endpoint, 'payload': copy.deepcopy(payload), 'at': watch.clock()})
                reply = self.agent.pop(0) if self.agent else [msg('기본 답변')]
            if callable(reply):
                reply = reply(payload)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, tuple) else (200, {'output': reply, 'usage': {}})
        with self.lock:
            self.calls.append({'endpoint': endpoint, 'payload': payload, 'at': watch.clock()})
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            reply = self.replies.pop(0) if self.replies else 0.5
        try:
            if self.delay:
                time.sleep(self.delay)
            if isinstance(reply, Exception):
                raise reply
            if isinstance(reply, tuple):
                return reply
            return 200, {'answers': [{'type': 'predicate', 'name': 'needs_investigation', 'probability': reply}],
                         'usage': {'input_tokens': 10}}
        finally:
            with self.lock:
                self.running -= 1


def fcall(name, args, call_id):
    return {'type': 'function_call', 'name': name, 'arguments': json.dumps(args), 'call_id': call_id}


def msg(text):
    return {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': text}]}


class FakeBase(Base):
    """가짜 OpenAI를 끼운 상태. 키 값은 SECRET, 호출 간격은 짧게 줄인다."""

    def setUp(self):
        super().setUp()
        self.saved = (openai_client.TRANSPORT, openai_client.api_key, watch.MIN_INTERVAL, watch.LIMIT)
        self.fake = FakeOpenAI()
        openai_client.TRANSPORT = self.fake
        openai_client.api_key = lambda: SECRET
        watch.MIN_INTERVAL = 0.2
        watch.GATE = watch.Gate()
        watch.WATCHER = watch.Watcher()
        self.responses = []

    def tearDown(self):
        openai_client.TRANSPORT, openai_client.api_key, watch.MIN_INTERVAL, watch.LIMIT = self.saved

    def req(self, method, path, body=None, headers=None):
        code, d = super().req(method, path, body, headers)
        self.responses.append(d)
        return code, d

    def start(self, advance=True):
        _, d = self.req('POST', '/api/watch/start', {})
        if advance:
            self.req('POST', '/api/advance', {'to': 180})   # run_id는 그대로, 13개 모두 공개
        return d['watch']['watch_id']

    def decide(self, wid, seq):
        return self.req('POST', '/api/watch/decide', {'watch_id': wid, 'seq': seq})


class DecisionsTest(FakeBase):
    def test_config_and_request_format(self):
        _, cfg = self.req('GET', '/api/config')
        self.assertEqual(cfg, {'has_key': True, 'decisions_model': 'gpt-6-luna', 'default_threshold': 0.5})
        wid = self.start()
        code, d = self.decide(wid, 3)
        self.assertEqual(code, 200)
        call = self.fake.calls[0]
        self.assertEqual(call['endpoint'], 'https://api.openai.com/v1/decisions')
        p = call['payload']
        self.assertEqual(p['model'], 'gpt-6-luna')
        self.assertEqual(p['questions'], [{'type': 'predicate', 'name': 'needs_investigation', 'instructions': watch.INSTRUCTIONS}])
        self.assertTrue(watch.INSTRUCTIONS.startswith('현재 이벤트에 새롭게 조사할 필요가'))
        lines = p['input'].split('\n')
        self.assertEqual(lines[0], '다음은 교육용 합성 생산라인 이벤트이다. 실제 공정 데이터가 아니다.')
        self.assertEqual(lines[1], '이벤트(JSON):')
        event = next(e for e in sim.TIMELINE if e['seq'] == 3)
        self.assertEqual('\n'.join(lines[2:]), json.dumps(event, ensure_ascii=False, indent=2))
        rec = d['record']
        self.assertEqual(rec['input'], p['input'])
        self.assertEqual(rec['decisions_api']['request'], {'method': 'POST', 'endpoint': call['endpoint'], 'json': p})
        self.assertNotIn('usage', rec['decisions_api']['response']['json'])
        self.assertTrue(rec['decisions_api']['response']['usage_omitted'])
        self.assertEqual(rec['decisions_api']['response']['status'], 200)

    def test_probability_kept_exactly_including_0_and_1(self):
        self.fake.replies = [0, 1, 0.123456789]
        wid = self.start()
        got = [self.decide(wid, s)[1]['record'] for s in (1, 2, 3)]
        self.assertEqual([(r['status'], r['probability']) for r in got], [('ok', 0), ('ok', 1), ('ok', 0.123456789)])
        _, st = self.req('GET', '/api/watch/state')
        self.assertEqual(st['decisions']['1']['probability'], 0)
        self.assertEqual(st['decisions']['2']['probability'], 1)

    def test_one_call_at_a_time_with_min_interval(self):
        self.fake.delay = 0.05
        wid = self.start()
        threads = [threading.Thread(target=self.decide, args=(wid, s)) for s in (1, 2, 3, 4)]
        for t in threads:
            t.start()
        code, _ = self.req('POST', '/api/decisions/test', {'input': '테스트'})   # 테스트 호출도 같은 관문
        for t in threads:
            t.join()
        self.assertEqual(code, 200)
        self.assertEqual(len(self.fake.calls), 5)
        self.assertEqual(self.fake.max_running, 1)
        starts = sorted(c['at'] for c in self.fake.calls)
        for a, b in zip(starts, starts[1:]):
            self.assertGreaterEqual(b - a, watch.MIN_INTERVAL - 0.01)

    def test_same_seq_decided_once(self):
        self.fake.delay = 0.3
        wid = self.start()
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.decide(wid, 2)[1])) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        _, again = self.decide(wid, 2)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(sorted(r['duplicate'] for r in results), [False, True])
        self.assertTrue(again['duplicate'])
        self.assertEqual(again['record'], results[0]['record'])

    def test_failures_are_kinds_not_numbers(self):
        self.fake.replies = [
            (500, {'error': {'message': 'server'}}),
            openai_client.NetworkError('timeout'),
            (200, {'answers': [{'type': 'refusal', 'name': 'needs_investigation'}]}),
            (200, {'answers': []}),
            (200, {'answers': [{'type': 'predicate', 'name': 'needs_investigation', 'probability': '0.7'}]}),
            (200, {'answers': [{'type': 'predicate', 'name': 'needs_investigation', 'probability': True}]}),
            (200, 'not json'),
        ]
        wid = self.start()
        got = [self.decide(wid, s)[1]['record'] for s in range(1, 8)]
        self.assertEqual([r['status'] for r in got],
                         ['http_error', 'network_error', 'refusal', 'format_error', 'format_error', 'format_error', 'format_error'])
        self.assertTrue(all(r['probability'] is None for r in got))
        self.assertEqual(len(self.fake.calls), 7)   # 자동 재시도 없음

    def test_no_key_makes_no_call(self):
        openai_client.api_key = lambda: None
        _, cfg = self.req('GET', '/api/config')
        self.assertFalse(cfg['has_key'])
        wid = self.start()
        _, d = self.decide(wid, 1)
        self.assertEqual(d['record']['status'], 'no_key')
        self.assertIsNone(d['record']['probability'])
        self.assertEqual(self.fake.calls, [])

    def test_ended_watch_is_skipped(self):
        wid = self.start()
        self.req('POST', '/api/watch/stop', {'watch_id': wid})
        _, d = self.decide(wid, 1)
        self.assertEqual(d['record']['status'], 'skipped')
        self.assertFalse(d['watch']['active'])
        self.assertEqual(d['watch']['stop_reason'], 'user_stop')
        self.assertEqual(self.fake.calls, [])

    def test_time_limit_and_run_change_end_the_watch(self):
        watch.LIMIT = 0.3
        wid = self.start()
        time.sleep(0.4)
        _, d = self.decide(wid, 1)
        self.assertEqual((d['record']['status'], d['watch']['stop_reason']), ('skipped', 'time_limit'))
        watch.LIMIT = 180
        wid = self.start()
        self.req('POST', '/api/reset', {})
        _, d = self.decide(wid, 1)
        self.assertEqual((d['record']['status'], d['watch']['stop_reason']), ('skipped', 'run_changed'))
        wid = self.start()
        old = watch.WATCHER.current
        self.start()
        self.assertEqual(old.stop_reason, 'restarted')
        self.assertEqual(self.decide(wid, 1)[0], 409)       # 이전 감시의 watch_id
        self.assertEqual(self.fake.calls, [])

    def test_watch_ending_while_waiting_skips_the_call(self):
        watch.MIN_INTERVAL = 1.0
        wid = self.start()
        self.decide(wid, 1)
        out = []
        t = threading.Thread(target=lambda: out.append(self.decide(wid, 2)[1]))
        t.start()
        time.sleep(0.2)                                     # seq 2는 간격 대기 중
        self.req('POST', '/api/watch/stop', {'watch_id': wid})
        t.join()
        self.assertEqual(out[0]['record']['status'], 'skipped')
        self.assertEqual(len(self.fake.calls), 1)

    def test_decisions_test_does_not_touch_watch_records(self):
        self.fake.replies = [0.2, 0.9]
        wid = self.start()
        self.decide(wid, 1)
        _, before = self.req('GET', '/api/watch/state')
        self.req('POST', '/api/watch/stop', {'watch_id': wid})
        code, d = self.req('POST', '/api/decisions/test', {'input': '편집한 입력'})
        self.assertEqual(code, 200)
        self.assertEqual((d['record']['status'], d['record']['probability']), ('ok', 0.9))
        self.assertEqual(self.fake.calls[-1]['payload']['input'], '편집한 입력')
        _, after = self.req('GET', '/api/watch/state')
        self.assertEqual(after['decisions'], before['decisions'])
        self.assertEqual(self.req('POST', '/api/decisions/test', {'input': '  '})[0], 400)
        self.assertEqual(self.req('POST', '/api/decisions/test', {'input': 'x' * 2001})[0], 400)
        self.assertEqual(len(self.fake.calls), 2)

    def test_bad_seq_and_unreleased_seq(self):
        wid = self.start(advance=False)                     # 공개된 이벤트는 seq 1뿐
        self.req('POST', '/api/pause', {})
        self.assertEqual(self.decide(wid, 5)[0], 400)
        self.assertEqual(self.decide(wid, 99)[0], 400)
        self.assertEqual(self.decide(wid, 'x')[0], 400)
        self.assertEqual(self.decide('nope', 1)[0], 409)
        self.assertEqual(self.fake.calls, [])

    def test_key_never_in_responses(self):
        wid = self.start()
        self.fake.replies = [(401, {'error': {'message': 'bad key'}})]
        self.decide(wid, 1)
        self.decide(wid, 2)
        self.req('POST', '/api/decisions/test', {'input': 'x'})
        self.req('GET', '/api/watch/state')
        self.req('GET', '/api/config')
        dump = json.dumps(self.responses, ensure_ascii=False)
        self.assertNotIn(SECRET, dump)
        self.assertNotIn('Bearer', dump)


class InvestigatorTest(FakeBase):
    def decided(self, seq=3, probability=0.9):
        """감시를 시작하고 seq를 주어진 확률로 판정해 둔다."""
        self.fake.replies = [probability]
        wid = self.start()
        _, d = self.decide(wid, seq)
        self.assertEqual(d['record']['status'], 'ok')
        return wid, d['record']

    def investigate(self, wid, seq, threshold=0.5):
        return self.req('POST', '/api/watch/investigate', {'watch_id': wid, 'seq': seq, 'threshold': threshold})

    def test_refuses_below_threshold_or_undecided_without_calling_agent(self):
        wid, _ = self.decided(seq=3, probability=0.4)
        self.assertEqual(self.investigate(wid, 3, 0.5)[0], 409)          # 기준값 미만
        self.assertEqual(self.investigate(wid, 4, 0.1)[0], 409)          # 판정 전
        self.assertEqual(self.investigate(wid, 3, 1.5)[0], 400)          # 기준값 범위 밖
        self.assertEqual(self.investigate(wid, 3, 'x')[0], 400)
        self.assertEqual(self.investigate(wid, 3, True)[0], 400)
        self.fake.replies = [(500, {})]
        self.decide(wid, 5)                                              # 판정 실패(http_error)
        self.assertEqual(self.investigate(wid, 5, 0)[0], 409)
        self.assertEqual(self.investigate('nope', 3, 0.1)[0], 409)
        self.assertEqual(self.fake.agent_calls(), [])
        _, st = self.req('GET', '/api/watch/state')
        self.assertEqual(st['investigations'], {})
        code, d = self.investigate(wid, 3, 0.4)                          # 확률 == 기준값이면 조사한다
        self.assertEqual((code, d['record']['status']), (200, 'done'))

    def test_tools_evidence_and_duplicate(self):
        wid, _ = self.decided(seq=3)
        self.fake.agent = [
            [{'type': 'reasoning', 'id': 'rs_1', 'summary': []},
             fcall('get_events', {'from_seq': 1, 'to_seq': 3}, 'c1'),
             fcall('get_maintenance', {'equipment': 'EQ-A'}, 'c2')],
            [fcall('get_lot_history', {'lot_id': 'LOT-001'}, 'c3')],
            [msg('원인 가설: ...\n근거: seq 3, PM-001\n추가 확인 사항: ...')],
        ]
        code, d = self.investigate(wid, 3)
        self.assertEqual(code, 200)
        rec = d['record']
        self.assertFalse(d['duplicate'])
        self.assertEqual(rec['status'], 'done')
        self.assertTrue(rec['answer'].startswith('원인 가설'))
        self.assertEqual(rec['steps'], 3)
        self.assertEqual([t['name'] for t in rec['tools']], ['get_events', 'get_maintenance', 'get_lot_history'])
        self.assertEqual(rec['tools'][0]['summary'], '이벤트 3건 (seq 1,2,3)')
        self.assertEqual(rec['tools'][1]['summary'], '정비 기록 1건 (PM-001)')
        self.assertEqual(rec['tools'][0]['args'], {'from_seq': 1, 'to_seq': 3})
        self.assertEqual(rec['evidence'], {'event_seqs': [1, 2, 3], 'maintenance_ids': ['PM-001']})
        self.assertEqual(rec['threshold'], 0.5)
        # 두 번째 모델 호출: 첫 output을 그대로 이어 붙이고 function_call_output을 추가했는지
        second = self.fake.agent_calls()[1]['payload']['input']
        self.assertEqual(second[1:4], [
            {'type': 'reasoning', 'id': 'rs_1', 'summary': []},
            fcall('get_events', {'from_seq': 1, 'to_seq': 3}, 'c1'),
            fcall('get_maintenance', {'equipment': 'EQ-A'}, 'c2')])
        outs = [i for i in second if i.get('type') == 'function_call_output']
        self.assertEqual([o['call_id'] for o in outs], ['c1', 'c2'])
        self.assertEqual([e['seq'] for e in json.loads(outs[0]['output'])['events']], [1, 2, 3])
        # 같은 seq는 한 번만
        code, d = self.investigate(wid, 3)
        self.assertTrue(d['duplicate'])
        self.assertEqual(d['record'], rec)
        self.assertEqual(len(self.fake.agent_calls()), 3)
        _, st = self.req('GET', '/api/watch/state')
        self.assertEqual(st['investigations']['3'], rec)

    def test_duplicate_while_running_returns_running_record(self):
        wid, _ = self.decided(seq=3)
        gate = threading.Event()

        def slow(_payload):
            gate.wait(5)
            return [msg('끝')]
        self.fake.agent = [slow]
        out = []
        t = threading.Thread(target=lambda: out.append(self.investigate(wid, 3)[1]))
        t.start()
        time.sleep(0.2)
        _, d = self.investigate(wid, 3)
        gate.set()
        t.join()
        self.assertTrue(d['duplicate'])
        self.assertEqual(d['record']['status'], 'running')
        self.assertEqual(out[0]['record']['status'], 'done')
        self.assertEqual(len(self.fake.agent_calls()), 1)

    def test_request_format_and_context_has_decision_input(self):
        wid, decision = self.decided(seq=3, probability=0.87)
        self.investigate(wid, 3, 0.5)
        p = self.fake.agent_calls()[0]['payload']
        self.assertEqual(p['model'], 'gpt-5.6-luna')
        self.assertEqual(p['instructions'], investigator.INSTRUCTIONS)
        self.assertEqual((p['tool_choice'], p['store'], p['reasoning']), ('auto', False, {'effort': 'none'}))
        self.assertEqual([t['name'] for t in p['tools']], ['get_lot_history', 'get_events', 'get_maintenance'])
        self.assertEqual(self.fake.agent_calls()[0]['endpoint'], 'https://api.openai.com/v1/responses')
        content = p['input'][0]['content']
        self.assertEqual(p['input'][0]['role'], 'user')
        self.assertTrue(content.startswith(decision['input'] + '\n'))
        self.assertIn('0.87', content)
        self.assertIn('0.5', content)
        self.assertIn('이 이벤트(seq 3)를 조사해 줘. 조회 도구는 seq 3까지 공개된 자료만 돌려준다.', content)

    def test_stops_before_next_call_when_watch_ends(self):
        wid, _ = self.decided(seq=3)

        def stop_then_call_tool(_payload):
            watch.WATCHER.stop(wid)                     # 모델 응답이 오는 사이 감시가 끝남
            return [fcall('get_events', {'from_seq': 1, 'to_seq': 3}, 'c1')]
        self.fake.agent = [stop_then_call_tool, [msg('이 호출은 일어나면 안 된다')]]
        _, d = self.investigate(wid, 3)
        rec = d['record']
        self.assertEqual(rec['status'], 'cancelled')
        self.assertIn('사용자 중지', rec['detail'])
        self.assertEqual(rec['tools'], [])              # 도구 호출 전에 멈춤
        self.assertEqual(len(self.fake.agent_calls()), 1)

        wid, _ = self.decided(seq=3)                    # 도구 실행 뒤 재생이 바뀜 → 다음 모델 호출 전에 멈춤
        self.fake.agent = [[fcall('get_events', {'from_seq': 3, 'to_seq': 3}, 'c1')]]
        orig = investigator.run_tool

        def tool_then_reset(*a):
            out = orig(*a)
            sim.PLAYBACK.reset()
            return out
        investigator.run_tool = tool_then_reset
        try:
            _, d = self.investigate(wid, 3)
        finally:
            investigator.run_tool = orig
        self.assertEqual(d['record']['status'], 'cancelled')
        self.assertIn('재생이 바뀜', d['record']['detail'])
        self.assertEqual(len(d['record']['tools']), 1)
        self.assertEqual(len(self.fake.agent_calls()), 2)   # 첫 감시 1회 + 이번 1회

    def test_cancelled_before_start_when_watch_already_ended(self):
        wid, _ = self.decided(seq=3)
        self.req('POST', '/api/watch/stop', {'watch_id': wid})
        _, d = self.investigate(wid, 3)
        self.assertEqual((d['record']['status'], d['record']['steps']), ('cancelled', 0))
        self.assertEqual(self.fake.agent_calls(), [])

    def test_tool_range_and_errors(self):
        self.req('POST', '/api/advance', {'to': 180})
        run_id = sim.PLAYBACK.run_id
        ok = lambda name, args: investigator.run_tool(name, json.dumps(args), run_id, 3)  # noqa: E731
        result, summary, err, seqs, _ = ok('get_events', {'from_seq': 1, 'to_seq': 3})
        self.assertIsNone(err)
        self.assertEqual(seqs, [1, 2, 3])
        result, _, _, seqs, _ = ok('get_lot_history', {'lot_id': 'LOT-001'})
        self.assertEqual(seqs, [1, 2, 3])                               # 이후 이벤트는 보이지 않음
        self.assertEqual(result['current_location'], 'EQ-A')
        for name, args in [('get_events', {'from_seq': 1, 'to_seq': 4}),   # 조사 대상 seq를 넘음
                           ('get_events', {'from_seq': 3, 'to_seq': 1}),
                           ('get_events', {'from_seq': 0, 'to_seq': 2}),
                           ('get_events', {'from_seq': '1', 'to_seq': 2}),
                           ('get_events', {}),
                           ('get_maintenance', {'equipment': 'XX'}),
                           ('get_lot_history', {'lot_id': 'LOT-999'}),
                           ('delete_everything', {})]:
            result, summary, err, seqs, ids = ok(name, args)
            self.assertEqual(set(result), {'error'}, (name, args))
            self.assertTrue(err and summary.startswith('오류'))
            self.assertEqual((seqs, ids), ([], []))
        result, *_ = investigator.run_tool('get_events', '{not json', run_id, 3)
        self.assertIn('error', result)
        result, *_ = investigator.run_tool('get_events', '{"from_seq":1,"to_seq":1}', 'old-run', 3)
        self.assertIn('error', result)

    def test_tool_error_goes_back_to_model_and_loop_continues(self):
        wid, _ = self.decided(seq=3)
        self.fake.agent = [[fcall('get_events', {'from_seq': 1, 'to_seq': 9}, 'c1')], [msg('자료 범위 밖')]]
        _, d = self.investigate(wid, 3)
        self.assertEqual(d['record']['status'], 'done')
        self.assertTrue(d['record']['tools'][0]['error'])
        self.assertEqual(d['record']['evidence'], {'event_seqs': [], 'maintenance_ids': []})
        out = self.fake.agent_calls()[1]['payload']['input'][-1]
        self.assertEqual(out['type'], 'function_call_output')
        self.assertIn('error', json.loads(out['output']))

    def test_step_limit_and_api_errors_are_not_retried(self):
        wid, _ = self.decided(seq=3)
        self.fake.agent = [[fcall('get_events', {'from_seq': 3, 'to_seq': 3}, 'c%d' % i)] for i in range(10)]
        _, d = self.investigate(wid, 3)
        self.assertEqual((d['record']['status'], d['record']['steps']), ('error', investigator.MAX_STEPS))
        self.assertEqual(len(self.fake.agent_calls()), investigator.MAX_STEPS)

        for reply, kind in [((500, {'error': {'message': 'Incorrect API key ' + SECRET}}), 'http_error'),
                            (openai_client.NetworkError('timeout'), 'network_error'),
                            ((200, {'no_output': True}), 'format_error')]:
            wid, _ = self.decided(seq=3)
            before = len(self.fake.agent_calls())
            self.fake.agent = [reply]
            _, d = self.investigate(wid, 3)
            self.assertEqual(d['record']['status'], 'error')
            self.assertIn(kind, d['record']['detail'])
            self.assertEqual(len(self.fake.agent_calls()) - before, 1)
        self.assertNotIn(SECRET, json.dumps(self.responses, ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
