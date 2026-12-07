# rag-lab

PDF를 업로드하고 파싱 → 청킹 → 임베딩·적재 → 검색·답변 생성 과정을 단계별로 확인하는 RAG 웹 앱입니다.
Python 서버와 HTML·CSS·JavaScript로 구성되어 있으며, 별도의 프런트엔드 빌드 과정은 없습니다.

## 시작하기

Python과 인터넷 연결, 발급받은 OpenAI API 키가 필요합니다. Python 3.12에서 실행을 확인했습니다.

1. `rag-lab.zip`의 압축을 풉니다.
2. `app.py`, `README.md`, `run.bat`이 있는 `rag-lab` 폴더에서 터미널을 엽니다.
3. 다음 명령으로 패키지를 설치하고 설정 파일을 만듭니다.

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

4. `.env`를 편집해 `OPENAI_API_KEY=` 뒤에 발급받은 키를 입력하고 저장합니다. 이미 `.env`를 설정했다면 복사 명령을 다시 실행하지 않습니다.
5. 앱을 실행합니다.

```powershell
python app.py
```

Windows에서는 `run.bat`을 더블클릭하거나 PowerShell에서 `.\run.bat`을 실행해도 됩니다.
브라우저가 자동으로 열립니다. 직접 열 때는 `http://127.0.0.1:8765/`로 접속합니다.
서버를 종료할 때는 실행한 터미널에서 `Ctrl+C`를 누릅니다.

PDF 자료는 별도로 준비합니다. 압축 파일에는 API 키, PDF, 벡터 DB가 들어 있지 않습니다.
파싱과 청킹은 로컬에서 실행합니다. 임베딩·검색·답변 생성은 OpenAI API를 호출하며 사용량에 따라 비용이 발생합니다.

## 화면과 데이터

- 업로드 & 파싱: PDF에서 추출한 글자 수와 페이지별 원문을 확인합니다. 새 파일을 선택하면 이전 파싱·청킹 결과를 초기화합니다.
- 청킹: 고정 길이·구조 경계·문단 중 전략을 선택하고 청크를 확인합니다.
- 임베딩: 청크를 `text-embedding-3-small`의 1,536차원 벡터로 변환해 ChromaDB에 적재합니다. 문서명을 누르면 저장된 원문·메타데이터·벡터를 확인합니다.
- 검색: 질문과 가까운 청크를 K개 검색합니다. `답변 생성`을 켜면 검색 근거를 사용해 `gpt-5.6-luna`가 답변을 생성합니다.

임베딩 탭의 `삭제` 열에 있는 휴지통 버튼은 해당 문서의 DB 기록을 삭제합니다.
`데이터베이스 비우기`는 모든 문서의 DB 기록을 삭제합니다. 삭제 전 확인창이 표시됩니다.
DB 기록을 삭제해도 업로드한 PDF와 현재 파싱·청킹 결과는 유지됩니다.

파싱·청킹 결과는 서버 메모리에 있습니다. 브라우저를 새로고침하면 현재 서버의 작업 상태를 읽고,
서버를 종료하면 사라집니다. 업로드 파일은 `data/`, 적재 결과는 `chroma_db/`에 저장되며,
이 폴더들은 실행 중 자동으로 생성됩니다.

## 코드 구조

```text
rag-lab/
  README.md           실행 방법과 코드 안내
  .env.example        API 키 설정 예시
  .gitignore          키·DB·업로드 파일 등 Git 제외 목록
  requirements.txt    Python 의존성
  run.bat             Windows 실행 파일
  app.py              앱 시작과 실행 환경 확인
  lab/
    __init__.py       Python 패키지
    config.py         모델·포트·청킹·검색 기본값
    parsing.py        PDF 텍스트 추출
    chunking.py       청킹 전략과 통계
    llm.py            OpenAI API HTTP 호출
    store.py          ChromaDB 적재·조회·검색·삭제
    answer.py         검색 근거로 답변 생성
    web.py            로컬 HTTP 서버·API·현재 작업 상태
  static/
    index.html        네 탭의 화면 구조
    style.css         색상·간격·좁은 화면 레이아웃
    app.js            화면 이벤트·API 요청·결과 표시
```

주요 호출 흐름은 `static/app.js → lab/web.py → 기능별 모듈`입니다.
임베딩과 답변 생성 요청은 `lab/llm.py`를 거칩니다.

## Claude Code로 살펴보기

`app.py`가 있는 폴더에서 Claude Code를 시작합니다. 먼저 다음과 같이 요청해 코드 구조와 호출 관계를 파악할 수 있습니다.

```text
README.md와 코드를 읽고 이 앱의 구조를 파악해 주세요.
업로드·파싱·청킹·임베딩·검색 과정마다 어떤 파일과 함수가 호출되는지 설명해 주세요.
현재는 코드를 수정하지 말고, .env와 업로드 문서, DB 파일은 읽지 마세요.
```

기능을 개선할 때는 변경할 동작과 확인 방법을 구체적으로 전달합니다.
화면 파일을 수정한 뒤에는 브라우저를 새로고침하고, Python 코드를 수정한 뒤에는 서버를 재시작합니다.
API 키는 채팅이나 코드에 붙여 넣지 않고 로컬 `.env`에만 설정합니다.

## API

- `GET /api/status`: 시스템·문서·청킹 현황
- `GET /api/document?page=1`: 현재 문서의 페이지 원문
- `GET /api/chunks`: 현재 청킹 결과
- `POST /api/document/reset`: 현재 파싱·청킹 상태 초기화
- `POST /api/upload`: PDF 업로드·파싱
- `POST /api/chunk`: 청킹
- `POST /api/embed`: 임베딩·DB 적재
- `POST /api/search`: 검색·선택적 답변 생성
- `POST /api/vector`: 지정한 문서·청크의 벡터 앞부분 조회
- `POST /api/store/document`: 문서별 DB 기록 조회 (`document`, 선택적 `offset`)
- `POST /api/store/delete-document`: 문서별 DB 기록 삭제 (`document`)
- `POST /api/reset`: 전체 DB 기록 삭제

## 실행이 안 될 때

- 패키지를 찾을 수 없으면 앱을 실행하는 Python으로 `python -m pip install -r requirements.txt`를 실행합니다.
- 키 오류가 나면 `.env`의 이름과 `OPENAI_API_KEY` 값을 확인합니다. 파일명이 `.env.txt`이면 읽지 못합니다.
- 포트 사용 중 오류가 나면 이미 실행한 rag-lab을 종료하거나 `lab/config.py`의 `PORT`를 바꿉니다.
- PDF에서 글자가 추출되지 않으면 이미지로 된 문서인지 확인합니다. 현재 앱에는 OCR이 없습니다.
