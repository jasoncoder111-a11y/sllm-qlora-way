"""sllm-qlora-way 채점기 (T-A 속성 판정). sqw.score가 불러 쓴다. G1에서 고정한다.

지표 (PROJECT.md G0 성공 기준)
- 주: f1 = 전체 사건×속성의 vulnerable=true micro-F1 (serve셋 ≥ 0.80)
- 보조: format_rate = 출력 스키마 통과율 (≥ 0.99)
- 보조: quote_secure_rate = 모델이 true라고 한 것 중, 후처리 후 원문에 실재하는 인용이 1개 이상 남은 비율 (≥ 0.95)
- 참고: precision, recall, raw_quote_valid_rate(후처리 전 인용 실재율), dropped_quote_rate,
  f1_ci95(사건 단위 부트스트랩 1,000회, seed 0)

규칙
- JSON을 못 읽거나 vulnerable이 bool이 아니면 예측은 false로 센다(형식 실패도 함께 기록).
- 인용 후처리(순서대로): ① 적힌 span_id 문단에 그대로 있음(NFC·공백 제거 후 부분 문자열)
  ② 다른 발췌 문단에 그대로 있음(span_id 교정) ③ 적힌 문단과의 부분 일치율 ≥ QUOTE_SIM ④ 아니면 버린다.
- 정답을 그대로 예측으로 넣어도 quote_secure_rate가 1이 아닐 수 있다. 정답 근거 문단이 serve 발췌에 없으면
  그 인용은 발췌 밖이기 때문이다. 모델은 자기 발췌에서만 인용하므로 이 지표의 상한은 1이다.
- 평가 행에는 build_eval.py가 넣은 meta.spans가 필요하다.
"""
from __future__ import annotations

import json
import random
import re
import unicodedata
from difflib import SequenceMatcher

QUOTE_SIM = 0.80   # 파일럿 값[추정]. G1 고정 후 바꾸지 않는다
BOOTSTRAP = 1000


def _json(s: str):
    m = re.search(r"\{.*\}", s or "", re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _norm(t: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", t or ""))


def quote_ok(quote: str, span_text: str | None) -> bool:
    if span_text is None or not isinstance(quote, str) or not quote.strip():
        return False
    q, t = _norm(quote), _norm(span_text)
    if q in t:
        return True
    sm = SequenceMatcher(None, q, t, autojunk=False)
    matched = sum(b.size for b in sm.get_matching_blocks())
    return matched / len(q) >= QUOTE_SIM


def _quote_valid(e: dict, spans: dict) -> bool:
    q = e.get("quote")
    if not isinstance(q, str) or not q.strip():
        return False
    nq = _norm(q)
    if nq in _norm(spans.get(e.get("span_id")) or ""):
        return True
    if any(nq in _norm(t) for t in spans.values()):   # span_id 교정
        return True
    return quote_ok(q, spans.get(e.get("span_id")))


def schema_ok(obj) -> bool:
    """구조만 본다. 인용이 발췌에 실재하는지는 quote 지표가 따로 잰다."""
    if not isinstance(obj, dict) or not isinstance(obj.get("vulnerable"), bool):
        return False
    rat, ev = obj.get("rationale"), obj.get("evidence")
    if not isinstance(rat, str) or not isinstance(ev, list):
        return False
    for e in ev:
        if not (isinstance(e, dict) and isinstance(e.get("span_id"), str) and isinstance(e.get("quote"), str)
                and len(e["quote"]) <= 200):
            return False
    if obj["vulnerable"]:
        return bool(rat.strip()) and 1 <= len(ev) <= 3
    return ev == []


def score_one(prediction: str, reference: str, row: dict) -> dict:
    spans = (row.get("meta") or {}).get("spans") or {}
    gold = bool(_json(reference)["vulnerable"])
    obj = _json(prediction)
    pred = isinstance(obj, dict) and obj.get("vulnerable") is True
    out = {"case": row.get("group"), "gold": gold, "pred": pred,
           "parse_ok": obj is not None, "format_ok": schema_ok(obj)}
    if pred:
        ev = obj.get("evidence") if isinstance(obj.get("evidence"), list) else []
        quotes = [e for e in ev if isinstance(e, dict)]
        valid = [e for e in quotes if _quote_valid(e, spans)]
        out.update(n_quotes=len(quotes), n_valid_quotes=len(valid), quote_secured=len(valid) >= 1)
    return out


def _prf(items: list[dict]) -> tuple[float, float, float]:
    tp = sum(1 for i in items if i["pred"] and i["gold"])
    fp = sum(1 for i in items if i["pred"] and not i["gold"])
    fn = sum(1 for i in items if not i["pred"] and i["gold"])
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def aggregate(items: list[dict]) -> dict:
    n = len(items)
    p, r, f1 = _prf(items)
    pp = [i for i in items if i["pred"]]
    nq = sum(i.get("n_quotes", 0) for i in pp)
    nv = sum(i.get("n_valid_quotes", 0) for i in pp)
    by_case: dict = {}
    for i in items:
        by_case.setdefault(i["case"], []).append(i)
    cases = sorted(by_case, key=str)
    rng, f1s = random.Random(0), []
    if len(cases) > 1:
        for _ in range(BOOTSTRAP):
            f1s.append(_prf([x for c in rng.choices(cases, k=len(cases)) for x in by_case[c]])[2])
        f1s.sort()
    r4 = lambda x: round(x, 4)  # noqa: E731
    return {
        "f1": r4(f1), "precision": r4(p), "recall": r4(r),
        "format_rate": r4(sum(i["format_ok"] for i in items) / n) if n else 0.0,
        "parse_rate": r4(sum(i["parse_ok"] for i in items) / n) if n else 0.0,
        "quote_secure_rate": r4(sum(i.get("quote_secured", False) for i in pp) / len(pp)) if pp else None,
        "raw_quote_valid_rate": r4(nv / nq) if nq else None,
        "dropped_quote_rate": r4(1 - nv / nq) if nq else None,
        "f1_ci95": [r4(f1s[int(0.025 * len(f1s))]), r4(f1s[int(0.975 * len(f1s)) - 1])] if f1s else None,
        "n_gold_pos": sum(i["gold"] for i in items), "n_pred_pos": len(pp), "n_cases": len(cases),
    }
