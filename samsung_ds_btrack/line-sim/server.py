"""교육용 합성 이벤트 재생 서버 (모의 생산라인).

Python 3.10+, 외부 패키지 불필요. 이 서버는 키 없이 동작한다.
6교시에서 Claude Code로 감시·Decisions 판정·조사 Agent를 이 서버에 직접 추가한다.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import investigator
import openai_client
import sim
import watch
from sim import PLAYBACK, ROOT

STATIC = {'/static/app.js': ('app.js', 'text/javascript; charset=utf-8'),
          '/static/style.css': ('style.css', 'text/css; charset=utf-8')}
CONTROL = ('reset', 'play', 'pause', 'advance')
MAX_BODY = 16384


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def file(self, path, ctype):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/':
            return self.file(ROOT / 'index.html', 'text/html; charset=utf-8')
        if url.path in STATIC:
            name, ctype = STATIC[url.path]
            return self.file(ROOT / 'static' / name, ctype)
        if url.path == '/api/config':
            return self.reply({'has_key': openai_client.has_key(),  # 키 값은 돌려주지 않는다
                               'decisions_model': openai_client.DECISIONS_MODEL,
                               'default_threshold': watch.DEFAULT_THRESHOLD})
        if url.path == '/api/watch/state':
            return self.reply(watch.WATCHER.state())
        try:
            params = parse_qs(url.query)
            status, events = PLAYBACK.snapshot(params)
            if url.path == '/api/status':
                self.reply(status)
            elif url.path == '/api/events':
                since = int(params.get('since', ['0'])[0])
                if since < 0:
                    raise ValueError('since는 0 이상의 seq입니다.')
                self.reply({**status, 'events': [e for e in events if e['seq'] > since]})
            elif url.path == '/api/lot/LOT-001':
                self.reply(sim.lot_payload(status, events))
            elif url.path == '/api/maintenance':
                self.reply(sim.maintenance_payload(status, params.get('equipment', [''])[0]))
            else:
                self.reply({'error': '주소를 찾을 수 없습니다.'}, 404)
        except LookupError as exc:
            self.reply({'error': str(exc)}, 409)
        except (ValueError, TypeError):
            self.reply({'error': '조회 인자를 확인하세요. 아직 공개되지 않은 시점은 조회할 수 없습니다.'}, 400)

    def do_POST(self):
        # 브라우저의 다른 사이트에서 재생을 조작하는 요청은 받지 않는다.
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            try:
                self.rfile.read(min(int(self.headers.get('Content-Length', '0')), MAX_BODY))
            except ValueError:
                pass
            self.reply({'error': '다른 사이트의 제어 요청입니다.'}, 403)
            return
        path = urlsplit(self.path).path
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 <= length <= MAX_BODY:
                raise ValueError('요청 크기를 확인하세요.')
            raw = self.rfile.read(length) if length else b''
            payload = json.loads(raw) if raw else {}
            if not isinstance(payload, dict):
                raise ValueError('JSON 객체가 필요합니다.')
            action = path.removeprefix('/api/')
            if action in CONTROL:
                return self.reply(PLAYBACK.control(action, payload))
            if action == 'watch/start':
                return self.reply(watch.WATCHER.start())
            if action == 'watch/stop':
                return self.reply(watch.WATCHER.stop(payload.get('watch_id')))
            if action == 'watch/decide':
                return self.reply(watch.WATCHER.decide(payload.get('watch_id'), payload.get('seq')))
            if action == 'watch/investigate':
                return self.reply(investigator.investigate(watch.WATCHER, payload.get('watch_id'),
                                                           payload.get('seq'), payload.get('threshold')))
            if action == 'decisions/test':
                return self.reply(watch.test_decision(payload.get('input')))
            self.reply({'error': '주소를 찾을 수 없습니다.'}, 404)
        except LookupError as exc:
            self.reply({'error': str(exc)}, 409)
        except (ValueError, TypeError) as exc:
            self.reply({'error': str(exc)}, 400)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8800)
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        print('Port is in use. Close the previous line-sim window, then try again.')
        return 1
    print(f'Line simulation: http://127.0.0.1:{args.port}/', flush=True)
    print('Synthetic classroom data only. Ctrl+C to stop.', flush=True)
    print('OPENAI_API_KEY: ' + ('found' if openai_client.has_key() else 'NOT FOUND'), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
