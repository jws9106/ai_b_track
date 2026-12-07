"""모의 생산라인 서버 테스트. 실제 API·키는 쓰지 않는다.

실행: python -m unittest discover -s tests -v   (line-sim 폴더에서)
"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402
import sim  # noqa: E402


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


if __name__ == '__main__':
    unittest.main()
