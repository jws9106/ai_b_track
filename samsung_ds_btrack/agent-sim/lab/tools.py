# -*- coding: utf-8 -*-
"""이 앱이 AI에게 제공하는 내장 도구 — 메모 파일 하나를 검색·저장·삭제하고 내용·제목을 수정한다.

이름은 `memo_tool_1~5`이다. 1~3은 파라미터가 `text` 하나이고,
내용 수정(4)은 `keyword`·`text`, 제목 수정(5)은 `keyword`·`title` 두 개를 받는다.
설명문은 화면에서 고칠 수 있다. 여기 적힌 것은 기본값이며,
화면에서 고친 값은 state/tool_overrides.json에 저장되어 이 값 위에 덮인다.
"""

import json
import os

from . import config


# ── 메모 파일 읽고 쓰기 ───────────────────────────────────────────────

def _load():
    path = config.notes_path()
    if not os.path.exists(path):
        raise IOError("메모 파일을 찾을 수 없습니다: %s" % path)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(notes):
    path = config.notes_path()
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        raise IOError("저장할 폴더가 없습니다: %s" % directory)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _matches(note, text):
    """낱말 단위 일치. "회의 메모"처럼 두 낱말이 와도 "회의"가 든 메모가 잡힌다.

    부분 문자열 일치("회의 메모" in "주간 회의 정리")로 두면 0건이 된다.
    """
    words = (text or "").split()
    if not words:
        return True
    hay = note.get("title", "") + " " + note.get("body", "")
    return any(w in hay for w in words)


def read_notes():
    """화면에 메모 목록을 보여주기 위한 함수. AI에게 주는 도구가 아니다."""
    try:
        return _load()
    except (IOError, ValueError):
        return []


def context_items():
    """도구 탭의 요청마다 사용자 메시지 앞에 넣는 메모 전체.

    LLM이 어떤 메모가 있는지 미리 알고 키워드·제목을 고르게 한다.
    요청마다 그 시점의 파일을 다시 읽으므로 앞선 수정이 반영된다.
    Context Window 계기판에서는 Context 항목으로 잡힌다.
    """
    try:
        notes = _load()
    except (IOError, ValueError):
        text = "[참고 자료 — 현재 메모 전체]\n메모 파일을 읽지 못했습니다."
    else:
        rows = [{"제목": n.get("title", ""), "내용": n.get("body", ""), "날짜": n.get("date", "")}
                for n in notes]
        text = ("[참고 자료 — 현재 메모 전체 %d건. 사용자의 요청이 아니다. "
                "메모를 바꾸는 일은 반드시 도구로 한다.]\n%s"
                % (len(rows), json.dumps(rows, ensure_ascii=False, indent=1)))
    return [{"role": "user", "content": text}]


def reset_notes():
    """seed 원본으로 되돌린다. 화면의 초기화 버튼이 부른다."""
    with open(config.SEED_NOTES_PATH, "r", encoding="utf-8") as f:
        seed = json.load(f)
    os.makedirs(os.path.dirname(config.NOTES_PATH), exist_ok=True)
    with open(config.NOTES_PATH, "w", encoding="utf-8") as f:
        json.dump(seed, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if os.path.exists(config.DATA_PATH_OVERRIDE):
        os.remove(config.DATA_PATH_OVERRIDE)
    return len(seed)


# ── 도구 함수 ─────────────────────────────────────────────────────────

def note_search(text=""):
    notes = _load()
    found = [n for n in notes if _matches(n, text)]
    return {
        "찾은 메모": [{"제목": n.get("title", ""), "내용": n.get("body", ""),
                    "날짜": n.get("date", "")} for n in found],
        "찾은 건수": len(found),
    }


def note_save(text=""):
    body = (text or "").strip()
    if not body:
        return {"오류": "저장할 내용이 비어 있습니다."}
    notes = _load()
    title = body.split("\n")[0][:30]
    notes.append({"title": title, "body": body, "date": ""})
    _save(notes)
    return {"저장한 제목": title, "전체 건수": len(notes)}


def note_delete(text=""):
    notes = _load()
    hit = [n for n in notes if _matches(n, text)]
    kept = [n for n in notes if not _matches(n, text)]
    _save(kept)
    return {"지운 메모": [n.get("title", "") for n in hit],
            "지운 건수": len(hit), "남은 건수": len(kept)}


def _best_matches(notes, keyword):
    """수정할 메모 후보의 위치 목록. 가장 잘 맞는 메모만 남긴다.

    _matches는 낱말 하나만 겹쳐도 일치로 본다. 수정에 그대로 쓰면
    "하반기 사내 교육 신청"이 본문에 "신청"이 든 다른 메모까지 잡아 여러 건이 된다.
    그래서 키워드가 제목과 똑같은 메모를 먼저 고르고, 없으면
    일치한 낱말 수가 가장 많은 메모만 후보로 남긴다.
    """
    key = keyword.strip()
    exact = [i for i, n in enumerate(notes) if n.get("title", "").strip() == key]
    if exact:
        return exact
    words = key.split()
    scores = []
    for i, n in enumerate(notes):
        hay = n.get("title", "") + " " + n.get("body", "")
        score = sum(1 for w in words if w in hay)
        if score:
            scores.append((score, i))
    if not scores:
        return []
    top = max(s for s, _ in scores)
    return [i for s, i in scores if s == top]


def _find_one(notes, keyword):
    """수정할 메모 한 건의 위치. 못 고르면 (None, 오류 결과)를 돌려준다.

    여러 건이 걸리면 아무것도 바꾸지 않고 후보 제목을 돌려준다.
    삭제와 달리 여러 메모를 한 번에 같은 값으로 덮어쓰는 일을 막기 위해서다.
    """
    hit = _best_matches(notes, keyword)
    if not hit:
        return None, {"오류": "키워드에 해당하는 메모가 없습니다.", "수정한 건수": 0}
    if len(hit) > 1:
        return None, {"오류": "키워드에 해당하는 메모가 여러 건이라 수정하지 않았습니다. 더 구체적인 키워드로 다시 시도하세요.",
                      "후보 제목": [notes[i].get("title", "") for i in hit], "수정한 건수": 0}
    return hit[0], None


def note_update(keyword="", text=""):
    """키워드에 맞는 메모 한 건의 **내용만** 바꾼다. 제목·날짜는 그대로 둔다.

    제목을 바꿀지는 도구가 정하지 않는다. 결과에 현재 제목과 안내를 실어,
    새 내용과 제목이 어긋나면 LLM이 사용자에게 묻게 한다.
    제목은 사용자가 답한 뒤 note_rename(memo_tool_5)으로 바꾼다.
    """
    body = (text or "").strip()
    if not (keyword or "").strip():
        return {"오류": "수정할 메모를 찾을 키워드가 비어 있습니다."}
    if not body:
        return {"오류": "새 내용이 비어 있습니다."}
    notes = _load()
    index, error = _find_one(notes, keyword)
    if error:
        return error
    note = notes[index]
    before = note.get("body", "")
    note["body"] = body
    _save(notes)
    return {"수정한 제목": note.get("title", ""), "이전 내용": before,
            "새 내용": body, "수정한 건수": 1,
            "제목": "바꾸지 않았습니다.",
            "안내": "새 내용과 제목이 맞지 않으면 제목을 직접 바꾸지 말고, "
                    "사용자에게 제목도 바꿀지와 새 제목을 물어보세요."}


def note_rename(keyword="", title=""):
    """키워드에 맞는 메모 한 건의 제목만 바꾼다. 내용·날짜는 그대로 둔다."""
    new_title = (title or "").strip()
    if not (keyword or "").strip():
        return {"오류": "제목을 바꿀 메모를 찾을 키워드가 비어 있습니다."}
    if not new_title:
        return {"오류": "새 제목이 비어 있습니다."}
    notes = _load()
    index, error = _find_one(notes, keyword)
    if error:
        return error
    note = notes[index]
    before = note.get("title", "")
    note["title"] = new_title
    _save(notes)
    return {"이전 제목": before, "새 제목": new_title, "수정한 건수": 1}


# ── 도구 목록 ─────────────────────────────────────────────────────────
# parameters는 1~3이 동일하고, 4·5는 keyword와 새 값 두 개다.

_TEXT_PARAM = {
    "type": "object",
    "properties": {"text": {"type": "string", "description": "입력 문자열"}},
    "required": ["text"],
}

TOOLS = [
    {
        "name": "memo_tool_1",
        "description": "저장된 메모 중 키워드에 해당하는 것을 찾아 목록으로 보여준다.",
        "parameters": _TEXT_PARAM,
        "function": note_search,
    },
    {
        "name": "memo_tool_2",
        "description": "새 메모를 저장한다.",
        "parameters": _TEXT_PARAM,
        "function": note_save,
    },
    {
        "name": "memo_tool_3",
        "description": "키워드에 해당하는 메모를 삭제한다. 되돌릴 수 없다.",
        "parameters": _TEXT_PARAM,
        "function": note_delete,
    },
    {
        "name": "memo_tool_4",
        "description": "키워드에 해당하는 메모 한 건의 내용만 새 내용으로 바꾼다. 제목은 바꾸지 않는다. "
                       "여러 건이 걸리면 바꾸지 않는다. 새 내용과 제목이 맞지 않으면 "
                       "사용자에게 제목도 바꿀지 물어본다.",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "수정할 메모를 찾을 키워드"},
                "text": {"type": "string", "description": "바꿔 넣을 새 내용"},
            },
            "required": ["keyword", "text"],
        },
        "function": note_update,
    },
    {
        "name": "memo_tool_5",
        "description": "키워드에 해당하는 메모 한 건의 제목만 바꾼다. 사용자가 새 제목을 직접 말했을 때만 쓴다. "
                       "새 제목을 지어내지 않는다.",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "제목을 바꿀 메모를 찾을 키워드 (지금 제목)"},
                "title": {"type": "string", "description": "사용자가 말한 새 제목"},
            },
            "required": ["keyword", "title"],
        },
        "function": note_rename,
    },
]
