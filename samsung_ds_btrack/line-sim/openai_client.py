"""OpenAI 호출 (표준 라이브러리 urllib만 사용).

키는 이 폴더의 .env(OPENAI_API_KEY=)에서 서버만 읽는다. 키 값은 반환·기록·출력하지 않는다.
자동 재시도는 하지 않는다. 실패는 0 같은 값으로 바꾸지 않고 상태 문자열로 돌려준다.

테스트에서는 TRANSPORT에 함수 (endpoint, payload) -> (http_status, body)를 넣어
실제 통신 대신 가짜 응답을 끼운다. body는 dict(JSON) 또는 파싱 전 문자열/바이트다.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / '.env'
API_BASE = 'https://api.openai.com/v1'
DECISIONS_ENDPOINT = API_BASE + '/decisions'
DECISIONS_MODEL = 'gpt-6-luna'
TIMEOUT = 60
TRANSPORT = None


def api_key():
    """.env의 OPENAI_API_KEY, 없으면 환경 변수. 값이 비어 있으면 None."""
    try:
        for line in ENV_PATH.read_text(encoding='utf-8-sig').splitlines():
            name, sep, value = line.strip().partition('=')
            if sep and name.strip() == 'OPENAI_API_KEY':
                value = value.strip().strip('"').strip("'")
                if value:
                    return value
    except OSError:
        pass
    return os.environ.get('OPENAI_API_KEY', '').strip() or None


def has_key():
    return api_key() is not None


class NetworkError(Exception):
    """응답을 받지 못함(연결 실패·시간 초과). 메시지에는 키를 넣지 않는다."""


def post(endpoint, payload):
    """POST 한 번. (http_status, body)를 돌려준다. 통신 실패는 NetworkError."""
    if TRANSPORT is not None:
        try:
            return TRANSPORT(endpoint, payload)
        except NetworkError:
            raise
        except Exception as exc:  # 가짜 전송의 실패도 네트워크 오류로 취급
            raise NetworkError(type(exc).__name__) from None
    key = api_key()
    req = urllib.request.Request(
        endpoint, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), method='POST',
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (key or '')})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except OSError:
            body = b''
        return exc.code, body
    except (urllib.error.URLError, OSError) as exc:
        raise NetworkError(type(exc).__name__) from None


def _as_json(body):
    if isinstance(body, (dict, list)):
        return body
    if isinstance(body, (bytes, bytearray)):
        body = bytes(body).decode('utf-8', 'replace')
    if isinstance(body, str):
        try:
            return json.loads(body)
        except ValueError:
            return body  # JSON이 아닌 본문은 문자열 그대로 기록
    return None


def decisions_payload(input_text, name, instructions):
    return {'model': DECISIONS_MODEL, 'input': input_text,
            'questions': [{'type': 'predicate', 'name': name, 'instructions': instructions}]}


def decide(input_text, name, instructions):
    """Decisions API를 정확히 1회 호출한다(키가 없으면 호출하지 않는다).

    반환: {'status', 'probability', 'error', 'decisions_api': {'request', 'response'}}
    status: ok · http_error · network_error · refusal · format_error · no_key
    """
    payload = decisions_payload(input_text, name, instructions)
    request = {'method': 'POST', 'endpoint': DECISIONS_ENDPOINT, 'json': payload}
    result = {'status': None, 'probability': None, 'error': None,
              'decisions_api': {'request': request, 'response': None}}
    if not has_key():
        result.update(status='no_key', error='API 키가 없습니다. .env를 확인하세요.')
        return result
    try:
        http_status, body = post(DECISIONS_ENDPOINT, payload)
    except NetworkError as exc:
        result.update(status='network_error', error=f'응답을 받지 못했습니다 ({exc}).')
        return result
    data = _as_json(body)
    shown = {k: v for k, v in data.items() if k != 'usage'} if isinstance(data, dict) else data
    result['decisions_api']['response'] = {'status': http_status, 'json': shown, 'usage_omitted': True}
    if not 200 <= http_status < 300:
        result.update(status='http_error', error=f'HTTP {http_status}')
        return result
    answers = data.get('answers') if isinstance(data, dict) else None
    if not isinstance(answers, list):
        result.update(status='format_error', error='answers 배열이 없습니다.')
        return result
    item = next((a for a in answers if isinstance(a, dict) and a.get('name') == name), None)
    if item is None and any(isinstance(a, dict) and a.get('type') == 'refusal' for a in answers):
        item = next(a for a in answers if isinstance(a, dict) and a.get('type') == 'refusal')
    if item is None:
        result.update(status='format_error', error=f'{name} 항목이 없습니다.')
    elif item.get('type') == 'refusal':
        result.update(status='refusal', error='모델이 판정을 거부했습니다.')
    else:
        p = item.get('probability')
        if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= 1:
            result.update(status='format_error', error='probability가 0~1 숫자가 아닙니다.')
        else:
            result.update(status='ok', probability=p)  # 0과 1도 그대로, 반올림하지 않는다
    return result


RESPONSES_ENDPOINT = API_BASE + '/responses'
RESPONSES_MODEL = 'gpt-5.6-luna'


def responses_payload(instructions, input_items, tools):
    return {'model': RESPONSES_MODEL, 'instructions': instructions, 'input': input_items,
            'tools': tools, 'tool_choice': 'auto', 'store': False, 'reasoning': {'effort': 'none'}}


def respond(instructions, input_items, tools):
    """Responses API를 정확히 1회 호출한다(키가 없으면 호출하지 않는다).

    반환: {'status', 'output', 'error', 'http_status'}
    status: ok · http_error · network_error · format_error · no_key. ok면 output은 리스트다.
    """
    result = {'status': None, 'output': None, 'error': None, 'http_status': None}
    if not has_key():
        result.update(status='no_key', error='API 키가 없습니다. .env를 확인하세요.')
        return result
    try:
        http_status, body = post(RESPONSES_ENDPOINT, responses_payload(instructions, input_items, tools))
    except NetworkError as exc:
        result.update(status='network_error', error=f'응답을 받지 못했습니다 ({exc}).')
        return result
    result['http_status'] = http_status
    data = _as_json(body)
    if not 200 <= http_status < 300:
        # 오류 본문의 메시지는 옮기지 않는다(401 메시지에 가려진 키 일부가 들어 있을 수 있다).
        result.update(status='http_error', error=f'HTTP {http_status}')
        return result
    output = data.get('output') if isinstance(data, dict) else None
    if not isinstance(output, list):
        result.update(status='format_error', error='output 배열이 없습니다.')
        return result
    result.update(status='ok', output=output)
    return result
