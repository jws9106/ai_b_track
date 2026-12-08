# -*- coding: utf-8 -*-
"""rag-lab 설정값. 화면에서 선택하는 값(청킹 전략·크기, K)을 제외한 설정은 여기에 모아 둔다."""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 경로 ────────────────────────────────────────────────────────────
DATA_DIR = os.path.join(ROOT, "data")          # 업로드한 PDF
STORE_DIR = os.path.join(ROOT, "chroma_db")    # 벡터 저장소
STATIC_DIR = os.path.join(ROOT, "static")

# ── 서버 ────────────────────────────────────────────────────────────
HOST = "127.0.0.1"
PORT = 8765

# ── 모델 ────────────────────────────────────────────────────────────
# 질문과 문서를 같은 모델로 임베딩한다. 차원은 dimensions로 줄일 수 있다(기본 1536).
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM = 1536
EMBED_BATCH = 100

# 답변을 생성하는 모델. 검색으로 꺼낸 청크를 근거로 문장을 만든다.
GEN_MODEL = "gpt-5.6-luna"
GEN_MAX_TOKENS = 1024

COLLECTION = "rag_lab"

# ── 청킹 ────────────────────────────────────────────────────────────
CHUNK_SIZE_DEFAULT = 500
CHUNK_SIZE_MIN = 100
CHUNK_SIZE_MAX = 2000

STRATEGIES = {
    "fixed": "고정 길이",
    "structure": "구조 경계",
    "paragraph": "문단",
    "semantic": "의미 기반",
}

# 의미 기반 청킹: 이웃 문장 유사도가 전체 유사도의 하위 몇 % 지점보다 낮으면 경계로 삼는다
SEMANTIC_PERCENTILE = 20
# 문장 임베딩에 보내는 최대 글자 수. 마침표 없이 긴 표·목차 덩어리가 한도를 넘지 않게 한다
SEMANTIC_EMBED_CHARS = 2000
# 의미 기반 청킹의 문장 유사도 기록(임베딩 화면의 그래프용). 문서마다 JSON 하나
PROFILE_DIR = os.path.join(DATA_DIR, "semantic_profiles")

# ── 검색 ────────────────────────────────────────────────────────────
TOP_K_DEFAULT = 5
TOP_K_MAX = 20

# BM25 키워드 검색. k1은 같은 단어가 반복될 때 점수가 포화되는 정도,
# b는 청크 길이 보정의 세기(0이면 보정 없음, 1이면 완전 보정)
BM25_K1 = 1.5
BM25_B = 0.75

# 하이브리드 검색(RRF). RRF_K가 클수록 1위와 아래 순위의 점수 차가 줄어든다(관례값 60).
# 두 방식에서 각각 이만큼(K보다 작으면 K) 후보를 꺼내 순위를 합친다.
RRF_K = 60
HYBRID_CANDIDATES = 20

# HyDE: 검색 전에 GEN_MODEL로 만드는 영문 가상 답변의 최대 출력 토큰
HYDE_MAX_TOKENS = 300

# 재정렬: 벡터 검색 후보마다 Decisions API로 "질문에 답할 근거인가"를 판정하고 그 확률로 다시 줄 세운다
DECISIONS_MODEL = "gpt-6-luna"
RERANK_CANDIDATES_DEFAULT = 20
RERANK_CANDIDATES_MAX = 50
RERANK_THRESHOLD_DEFAULT = 0.5       # 이 확률 이상인 청크만 답변 근거로 쓴다
RERANK_WORKERS = 5                   # Decisions 동시 호출 수


def api_key():
    """.env 또는 환경변수에서 OpenAI API 키를 읽는다."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    path = os.path.join(ROOT, ".env")
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() == "OPENAI_API_KEY":
                    return v.strip().strip("'\"")
    return ""
