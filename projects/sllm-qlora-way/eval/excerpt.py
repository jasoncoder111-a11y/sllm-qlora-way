"""BM25 속성별 발췌 (서빙 조건). 표준 라이브러리만 쓴다.

파일럿 `opis-gold-benchmarks` 3929427 `scripts/build_qlora_dataset.py`의 BM25(토크나이저, k1=1.5, b=0.75,
예산 1,536~2,048 추정 토큰, 토큰 추정식)를 그대로 옮겼다. 다른 점은 두 가지다.

1. serve 모드는 정답 근거 문단을 앞에 넣지 않는다. 파일럿 학습셋은 정답 문단을 맨 앞에 넣어서(oracle)
   test F1 0.838이 서빙 성능이 아니었다. oracle 모드는 참고 지표용으로만 남긴다.
2. 길이 자르기에 정답(assistant) 길이를 쓰지 않는다. 파일럿은 정답 JSON 길이로 발췌를 잘랐는데,
   정답 길이는 라벨에 따라 달라서 입력에 라벨 신호가 샌다. 여기서는 고정 출력 예약(OUTPUT_RESERVE)만 뺀다.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

EXCERPT_MIN_TOKENS = 1536
EXCERPT_MAX_TOKENS = 2048
MAX_SEQ_TOKENS = 3072
OUTPUT_RESERVE = 512   # 정답 길이와 무관한 고정 예약

TA_SYSTEM = (
    "당신은 한국수력원자력(KHNP) 원자력안전문화 10원칙·40속성 기준으로 원전 사건조사보고서를 판정하는 전문가입니다.\n"
    "주어진 속성 정의 1개와 보고서 발췌만 사용하여 이 사건에서 해당 속성이 취약(vulnerable=true)했는지 판정하세요.\n"
    "- 보고서 본문에서 속성 정의에 반하는 행동·조건을 글자 그대로 인용할 수 있고 사건 원인과 연결될 때만 vulnerable=true로 답합니다.\n"
    "- 사건 발생 자체·결과·사후 개선조치만으로는 취약 근거로 삼지 않습니다.\n"
    "- 반드시 JSON 하나({\"vulnerable\": bool, \"rationale\": str, \"evidence\": [{\"span_id\": str, \"quote\": str}]})만 출력하세요."
)


def normalize_for_match(text: str) -> str:
    """NFC + 공백 전부 제거. 인용 일치 판정용(파일럿과 같음)."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def estimate_tokens(text: str) -> int:
    """한글 1.5자/토큰, 그 밖 3.5자/토큰의 보수적 추정(파일럿과 같음)."""
    if not text:
        return 0
    hangul = sum(1 for ch in text if "\uac00" <= ch <= "\ud7a3")
    return max(1, int(round(hangul / 1.5 + (len(text) - hangul) / 3.5)))


def tokenize_korean(text: str) -> list[str]:
    """단어 + 한글 단어의 글자 bigram."""
    tokens: list[str] = []
    for w in re.findall(r"[가-힣a-zA-Z0-9]+", text.lower()):
        tokens.append(w)
        if len(w) >= 2 and any("\uac00" <= ch <= "\ud7a3" for ch in w):
            tokens.extend(w[i:i + 2] for i in range(len(w) - 1))
    return tokens


def rank_bm25(query: str, paragraphs: list[dict]) -> list[tuple[float, dict]]:
    """사건 안 문단을 속성 질의와의 BM25 점수로 정렬. 동점은 (pdf_page, para_id) 순."""
    if not paragraphs:
        return []
    q_tokens = tokenize_korean(query)
    docs = [tokenize_korean(p["text"]) for p in paragraphs]
    n = len(paragraphs)
    avgdl = sum(len(d) for d in docs) / max(1, n)
    df: Counter[str] = Counter()
    for d in docs:
        df.update(set(d))
    k1, b = 1.5, 0.75
    scored = []
    for p, d in zip(paragraphs, docs):
        tf, dl, s = Counter(d), len(d), 0.0
        for q in q_tokens:
            if q in tf:
                idf = math.log(1.0 + (n - df[q] + 0.5) / (df[q] + 0.5))
                s += idf * (tf[q] * (k1 + 1.0)) / max(1e-9, tf[q] + k1 * (1.0 - b + b * dl / max(1.0, avgdl)))
        scored.append((s, p))
    scored.sort(key=lambda it: (-it[0], it[1].get("pdf_page") or 0, it[1]["para_id"]))
    return scored


def _ptok(p: dict) -> int:
    return estimate_tokens(f"{p['header']} {p['text']}")


def select_excerpt(query: str, paragraphs: list[dict], required: list[str] | None = None,
                   budget: int = EXCERPT_MAX_TOKENS) -> tuple[list[dict], dict[str, float]]:
    """발췌 문단 목록과 BM25 점수. required(oracle 모드)가 있으면 그 문단을 먼저 넣는다."""
    by_id = {p["para_id"]: p for p in paragraphs}
    selected, seen = [], set()
    for pid in required or []:
        if pid in by_id and pid not in seen:
            selected.append(by_id[pid])
            seen.add(pid)
    ranked = rank_bm25(query, paragraphs)
    used = sum(_ptok(p) for p in selected)
    for _s, p in ranked:
        if p["para_id"] in seen:
            continue
        t = _ptok(p)
        if used + t > budget and (used >= EXCERPT_MIN_TOKENS or selected):
            break
        selected.append(p)
        seen.add(p["para_id"])
        used += t
    return selected, {p["para_id"]: s for s, p in ranked}


def attribute_query(attr: dict) -> str:
    return f"{attr['code']} {attr['name']} {attr['definition']}"


def user_message(case_id: str, attr: dict, excerpt_paras: list[dict]) -> str:
    body = "\n\n".join(f"{p['header']} {p['text']}" for p in excerpt_paras)
    return (f"[사건] {case_id}\n"
            f"[평가 속성] {attr['code']} ({attr['name']}): {attr['definition']}\n\n"
            f"[보고서 발췌]\n{body}\n\n"
            f"[과제] 위 발췌만을 근거로 {attr['code']} 속성의 취약 여부를 JSON으로 판정하세요.")


def build_prompt(case_id: str, attr: dict, paragraphs: list[dict], mode: str = "serve",
                 gold_span_ids: list[str] | None = None) -> tuple[str, list[dict], dict[str, float]]:
    """(user 메시지, 발췌 문단, BM25 점수). 길이는 system+user+OUTPUT_RESERVE ≤ MAX_SEQ_TOKENS로 자른다."""
    if mode not in ("serve", "oracle"):
        raise ValueError(mode)
    required = gold_span_ids if mode == "oracle" else None
    paras, scores = select_excerpt(attribute_query(attr), paragraphs, required)
    msg = user_message(case_id, attr, paras)
    while len(paras) > 1 and estimate_tokens(TA_SYSTEM) + estimate_tokens(msg) + OUTPUT_RESERVE > MAX_SEQ_TOKENS:
        paras = paras[:-1]
        msg = user_message(case_id, attr, paras)
    return msg, paras, scores
