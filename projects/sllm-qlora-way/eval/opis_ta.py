"""OPIS T-A(사건 1건 × 속성 1개) 운영 조건 입력 만들기와 인용 후처리. G1에서 고정한다.

운영 조건(serve): 보고서 전체 문단에서 BM25가 속성별 발췌를 고른다. 정답 근거 문단을 앞에 넣지 않는다.
  - 문단: 파일럿 S0 전처리 결과 `data/preprocessed/<case>/paragraphs.jsonl` (para_id, header, text, pdf_page ...)
  - 질의: "<속성코드> <속성명> <정의>", 예산 4,096 추정 토큰(2026-12-19 결정, 파일럿은 2,048)
  - BM25(k1=1.5, b=0.75), 토큰 = 단어 + 한글 2글자 묶음, 동점은 (pdf_page, para_id) 순, 발췌는 점수 순서로 나열

이 알고리즘·프롬프트는 예산을 2,048로 두면 파일럿 학습 데이터를 만든 코드와 글자까지 같아야 한다:
  worldinyj/opis-gold-benchmarks scripts/build_qlora_dataset.py (정답 근거 선배치 제외)
  gold/qlora/exaone3.5-7.8b/colab_t4/webapp/pipeline.py (BM25Index, ta_messages)
tests/test_opis_eval.py가 파일럿 T-A의 비취약 예제(정답 근거 선배치가 없던 예제)로 재현을 확인한다.

명령:
  python projects/sllm-qlora-way/eval/opis_ta.py build \
      --preprocessed <opis 저장소>/data/preprocessed --cases ROOT-101,ROOT-102 \
      --labels <labels.jsonl> --out <serve.jsonl>
  labels.jsonl 한 줄: {"case_id", "attribute", "vulnerable", "rationale", "evidence": [{"span_id","quote"}],
                      "source": "ai_consensus|ai_panel|human", "generator": "..."}
  --labels 없이 실행하면 정답 자리가 빈 프롬프트만 만든다(확인용, 채점 불가).
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAXONOMY_PATH = HERE / "taxonomy.json"

BUDGET_TOKENS = 4096
PILOT_BUDGET_TOKENS = 2048  # 파일럿 재현 테스트용
EXCERPT_MIN_TOKENS = 1536
K1, B = 1.5, 0.75
QUOTE_MAX_CHARS = 200
EVIDENCE_MAX = 3
FUZZY_THRESHOLD = 0.80  # 2026-12-19 확정. 0이면 퍼지 복구를 끈다.
# test 사건(ROOT-101~109)의 제목·원인 분류가 실린 학습용 보고서 문단. build에서 뺀다(2026-12-19 누수 검사).
LEAK_PARA_PREFIXES = ("ROOT-013-p014-02", "ROOT-013-p032-", "ROOT-013-p033-", "ROOT-013-p034-", "ROOT-013-p035-",
                      "ROOT-027-p010-01")

TA_SYSTEM = (
    "당신은 한국수력원자력(KHNP) 원자력안전문화 10원칙·40속성 기준으로 원전 사건조사보고서를 판정하는 전문가입니다.\n"
    "주어진 속성 정의 1개와 보고서 발췌만 사용하여 이 사건에서 해당 속성이 취약(vulnerable=true)했는지 판정하세요.\n"
    "- 보고서 본문에서 속성 정의에 반하는 행동·조건을 글자 그대로 인용할 수 있고 사건 원인과 연결될 때만 vulnerable=true로 답합니다.\n"
    "- 사건 발생 자체·결과·사후 개선조치만으로는 취약 근거로 삼지 않습니다.\n"
    "- 반드시 JSON 하나({\"vulnerable\": bool, \"rationale\": str, \"evidence\": [{\"span_id\": str, \"quote\": str}]})만 출력하세요."
)


# ------------------------------------------------------------------ 공통
def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def norm_match(s: str) -> str:
    """인용 대조용: NFC 후 모든 공백 제거 (파일럿 norm_match와 같음)."""
    return re.sub(r"\s+", "", nfc(s))


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    h = sum(1 for ch in text if "가" <= ch <= "힣")
    return max(1, int(round(h / 1.5 + (len(text) - h) / 3.5)))


def load_taxonomy(path: Path = TAXONOMY_PATH) -> list[dict]:
    """→ [{code, name, definition, principle}] 40개, 택소노미 순서."""
    t = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{**a, "principle": p["code"]} for p in t["principles"] for a in p["attributes"]]


def load_paragraphs(preprocessed: Path, case_id: str) -> list[dict]:
    with open(Path(preprocessed) / case_id / "paragraphs.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# ------------------------------------------------------------------ BM25 발췌
def tokenize_korean(text: str) -> list[str]:
    toks = []
    for w in re.findall(r"[가-힣a-zA-Z0-9]+", text.lower()):
        toks.append(w)
        if len(w) >= 2 and any("가" <= ch <= "힣" for ch in w):
            toks.extend(w[i : i + 2] for i in range(len(w) - 1))
    return toks


class BM25Index:
    def __init__(self, paragraphs: list[dict]):
        self.paras = paragraphs
        self.docs = [Counter(tokenize_korean(p["text"])) for p in paragraphs]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avgdl = sum(self.lens) / max(1, len(self.docs))
        self.df: Counter = Counter()
        for d in self.docs:
            self.df.update(d.keys())

    def rank(self, query: str) -> list[tuple[float, dict]]:
        n = len(self.paras)
        q = tokenize_korean(query)
        scored = []
        for p, tf, dl in zip(self.paras, self.docs, self.lens):
            s = 0.0
            for t in q:
                if t in tf:
                    idf = math.log(1.0 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                    s += idf * (tf[t] * (K1 + 1.0)) / max(1e-9, tf[t] + K1 * (1.0 - B + B * dl / max(1.0, self.avgdl)))
            scored.append((s, p))
        scored.sort(key=lambda x: (-x[0], x[1]["pdf_page"], x[1]["para_id"]))
        return scored

    def excerpt(self, query: str, budget_tokens: int = BUDGET_TOKENS) -> tuple[str, list[dict]]:
        sel, used = [], 0
        for _s, p in self.rank(query):
            t = estimate_tokens(f"{p['header']} {p['text']}")
            if used + t > budget_tokens and (used >= EXCERPT_MIN_TOKENS or sel):
                break
            sel.append(p)
            used += t
        return "\n\n".join(f"{p['header']} {p['text']}" for p in sel), sel


def attribute_query(attr: dict) -> str:
    return f"{attr['code']} {attr['name']} {attr['definition']}"


def ta_user(case_id: str, attr: dict, excerpt: str) -> str:
    return (
        f"[사건] {case_id}\n"
        f"[평가 속성] {attr['code']} ({attr['name']}): {attr['definition']}\n\n"
        f"[보고서 발췌]\n{excerpt}\n\n"
        f"[과제] 위 발췌만을 근거로 {attr['code']} 속성의 취약 여부를 JSON으로 판정하세요."
    )


def drop_leaky(paragraphs: list[dict]) -> list[dict]:
    return [p for p in paragraphs if not p["para_id"].startswith(LEAK_PARA_PREFIXES)]


def build_case_rows(case_id: str, paragraphs: list[dict], taxonomy: list[dict],
                    labels: dict[str, dict] | None = None) -> list[dict]:
    """사건 1건 → 속성 40개 행(sqw 데이터 형식). labels: {속성코드: 정답 레코드}."""
    idx = BM25Index(paragraphs)
    rows = []
    for attr in taxonomy:
        excerpt, sel = idx.excerpt(attribute_query(attr))
        msgs = [{"role": "system", "content": TA_SYSTEM},
                {"role": "user", "content": ta_user(case_id, attr, excerpt)}]
        meta = {
            "case_id": case_id,
            "attribute": attr["code"],
            "principle": attr["principle"],
            "category": attr["principle"],
            "condition": "serve_bm25",
            "excerpt_ids": [p["para_id"] for p in sel],
            "spans": {p["para_id"]: p["text"] for p in sel},
        }
        lab = (labels or {}).get(attr["code"])
        if lab is not None:
            target = {
                "vulnerable": bool(lab["vulnerable"]),
                "rationale": lab.get("rationale", "") if lab["vulnerable"] else lab.get("rationale", ""),
                "evidence": [{"span_id": e["span_id"], "quote": e["quote"]} for e in (lab.get("evidence") or [])]
                if lab["vulnerable"] else [],
            }
            msgs.append({"role": "assistant", "content": json.dumps(target, ensure_ascii=False)})
            gold_ids = {e["span_id"] for e in target["evidence"]}
            meta["gold_span_in_excerpt"] = bool(gold_ids & set(meta["excerpt_ids"])) if gold_ids else None
            meta["source"] = lab.get("source")
            meta["generator"] = lab.get("generator")
        rows.append({"id": f"TA-{case_id}-{attr['code']}", "group": case_id, "messages": msgs, "meta": meta})
    return rows


# ------------------------------------------------------------------ 출력 해석과 인용 후처리
def parse_strict(text: str):
    """앞뒤 공백 외 다른 글이 없는 JSON 객체 하나만 인정. 아니면 None."""
    try:
        j = json.loads(text.strip())
    except (json.JSONDecodeError, AttributeError):
        return None
    return j if isinstance(j, dict) else None


def parse_lenient(text: str):
    """판정용: 엄격 해석이 안 되면 첫 '{'부터 마지막 '}'까지를 해석. 실패하면 None."""
    j = parse_strict(text)
    if j is not None:
        return j
    m = re.search(r"\{.*\}", text or "", flags=re.S)
    if not m:
        return None
    try:
        j = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return j if isinstance(j, dict) else None


def decision(text: str) -> bool:
    """판정값. 해석 불가·vulnerable이 bool이 아니면 False(비취약)로 본다."""
    j = parse_lenient(text)
    return bool(j) and j.get("vulnerable") is True


def format_errors(text: str, excerpt_ids: list[str]) -> list[str]:
    """PROJECT.md G0 출력 형식 위반 목록. 비어 있으면 준수."""
    j = parse_strict(text)
    if j is None:
        return ["json_object"]
    errs = []
    if set(j) != {"vulnerable", "rationale", "evidence"}:
        errs.append("keys")
    v, r, ev = j.get("vulnerable"), j.get("rationale"), j.get("evidence")
    if not isinstance(v, bool):
        errs.append("vulnerable_type")
    if not isinstance(r, str):
        errs.append("rationale_type")
    elif v is True and not r.strip():
        errs.append("rationale_empty")
    if not isinstance(ev, list):
        errs.append("evidence_type")
        return errs
    if v is True and not (1 <= len(ev) <= EVIDENCE_MAX):
        errs.append("evidence_count")
    if v is False and ev:
        errs.append("evidence_not_empty")
    ids = set(excerpt_ids)
    for e in ev:
        if not isinstance(e, dict) or set(e) != {"span_id", "quote"}:
            errs.append("evidence_item")
            continue
        if not isinstance(e["span_id"], str) or e["span_id"] not in ids:
            errs.append("span_id_not_in_excerpt")
        if not isinstance(e["quote"], str) or not e["quote"].strip():
            errs.append("quote_empty")
        elif len(e["quote"]) > QUOTE_MAX_CHARS:
            errs.append("quote_too_long")
    return errs


def _best_ratio(q: str, text: str) -> float:
    """정규화한 인용 q와 같은 길이의 원문 조각 중 가장 비슷한 비율(0~1)."""
    if not q or not text:
        return 0.0
    n = len(q)
    if len(text) <= n:
        return difflib.SequenceMatcher(None, q, text, autojunk=False).ratio()
    best = 0.0
    sm = difflib.SequenceMatcher(None, autojunk=False)
    sm.set_seq2(q)
    step = max(1, n // 4)
    for i in range(0, len(text) - n + 1, step):
        sm.set_seq1(text[i : i + n])
        if sm.real_quick_ratio() <= best or sm.quick_ratio() <= best:
            continue
        best = max(best, sm.ratio())
    return best


def check_quote(span_id: str, quote: str, spans: dict[str, str], fuzzy: float = FUZZY_THRESHOLD) -> str:
    """인용 하나의 판정.
    exact: 지정 문단에 그대로 있음 / moved: 다른 발췌 문단에 그대로 있음(span_id만 틀림)
    fuzzy: 지정 문단과 유사도 ≥ 임계 / dropped: 버림
    """
    q = norm_match(quote or "")
    if not q:
        return "dropped"
    own = spans.get(span_id)
    if own is not None and q in norm_match(own):
        return "exact"
    if any(q in norm_match(t) for t in spans.values()):
        return "moved"
    if fuzzy and own is not None and _best_ratio(q, norm_match(own)) >= fuzzy:
        return "fuzzy"
    return "dropped"


def postprocess(text: str, spans: dict[str, str], fuzzy: float = FUZZY_THRESHOLD) -> dict:
    """판정과 인용 후처리 결과. kept_* = 후처리 후 남은 인용 수."""
    j = parse_lenient(text)
    vuln = bool(j) and j.get("vulnerable") is True
    ev = j.get("evidence") if j and isinstance(j.get("evidence"), list) else []
    marks, kept_spans = [], set()  # kept_spans: 남은 인용이 실제로 있는 문단(moved는 교정된 문단)
    for e in ev:
        if not isinstance(e, dict):
            marks.append("dropped")
            continue
        sid, quote = str(e.get("span_id", "")), str(e.get("quote", ""))
        mark = check_quote(sid, quote, spans, fuzzy)
        marks.append(mark)
        if mark in ("exact", "fuzzy"):
            kept_spans.add(sid)
        elif mark == "moved":
            kept_spans |= {k for k, t in spans.items() if norm_match(quote) in norm_match(t)}
    c = Counter(marks)
    return {
        "vulnerable": vuln,
        "n_quotes": len(marks),
        "exact": c["exact"],
        "moved": c["moved"],
        "fuzzy": c["fuzzy"],
        "dropped": c["dropped"],
        "kept_strict": c["exact"] + c["moved"],
        "kept": c["exact"] + c["moved"] + c["fuzzy"],
        "kept_spans": sorted(kept_spans),
    }


# ------------------------------------------------------------------ CLI
def _read_labels(path: str) -> dict[str, dict[str, dict]]:
    out: dict[str, dict[str, dict]] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                out.setdefault(r["case_id"], {})[r["attribute"]] = r
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="운영 조건(BM25) T-A 평가 JSONL 만들기")
    b.add_argument("--preprocessed", required=True)
    b.add_argument("--cases", required=True, help="쉼표로 구분한 사건 ID")
    b.add_argument("--labels", default=None)
    b.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    tax = load_taxonomy()
    labels = _read_labels(a.labels) if a.labels else {}
    rows, missing = [], []
    for case in [c.strip() for c in a.cases.split(",") if c.strip()]:
        lab = labels.get(case)
        if a.labels:
            missing += [f"{case}-{t['code']}" for t in tax if t["code"] not in (lab or {})]
        rows += build_case_rows(case, drop_leaky(load_paragraphs(Path(a.preprocessed), case)), tax, lab)
    if missing:
        print(f"[오류] 정답이 없는 사건×속성 {len(missing)}개: {missing[:10]}", file=sys.stderr)
        return 1
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pos = [r for r in rows if r["meta"].get("gold_span_in_excerpt") is not None]
    hit = sum(1 for r in pos if r["meta"]["gold_span_in_excerpt"])
    print(f"{len(rows)}행 → {a.out}" + (f" | 취약 {len(pos)}건 중 정답 근거 문단이 발췌에 든 행 {hit}건" if pos else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
