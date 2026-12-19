"""sllm-qlora-way 채점기 (OPIS T-A). sqw.score가 불러 쓴다. G1에서 고정한다.

  python -m sqw.score projects/sllm-qlora-way/eval/scorer.py <predictions.jsonl> --out <metrics.json> [--by category]

predictions 한 줄: {"id", "group"(사건), "prediction", "reference", "meta": {"excerpt_ids", "spans", ...}}
  (평가 JSONL은 eval/opis_ta.py build로 만든다. meta는 sqw.predict가 그대로 옮긴다.)

지표 (PROJECT.md G0 성공 기준):
  주   f1               사건×속성 전체의 vulnerable=true micro-F1. 판정은 관대 해석(첫 JSON 객체), 해석 불가는 비취약.
  보조 format_rate      출력이 G0 형식을 그대로 지킨 비율(엄격 해석: JSON 객체 하나만, 키·타입·개수·span_id·200자)
  보조 cite_secured     후처리 후, 모델이 vulnerable=true로 답한 행 중 남은 인용이 1개 이상인 비율
                         후처리: 지정 문단에 그대로(exact) → 다른 발췌 문단에 그대로(moved, span_id 교정)
                                 → 지정 문단과 유사도 ≥ FUZZY_THRESHOLD(fuzzy) → 아니면 버림
  참고 cite_secured_strict(퍼지 없이), quote_real_raw(후처리 전 인용 실재율 = exact/전체 인용),
       cite_gold_match(정답·예측이 모두 취약이고 정답 근거 문단이 발췌에 1개 이상 있는 행 중,
         남은 인용이 정답 근거와 같은 문단을 1개 이상 가리키는 비율. 분모는 cite_gold_match_n.
         다른 문단의 인용도 옳을 수 있으므로 합격 기준으로 쓰지 않는다),
       quote_dropped_rate, precision, recall, tp/fp/fn/tn, f1_ci95(사건 단위 부트스트랩 2,000회, seed 0)
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opis_ta as T  # noqa: E402

BOOTSTRAP_N = 2000
BOOTSTRAP_SEED = 0


def score_one(prediction: str, reference: str, row: dict) -> dict:
    meta = row.get("meta") or {}
    spans = meta.get("spans") or {}
    ref = T.parse_strict(reference)
    if ref is None or not isinstance(ref.get("vulnerable"), bool):
        raise ValueError(f"{row.get('id')}: 정답(reference)이 G0 형식 JSON이 아님")
    pp = T.postprocess(prediction, spans)
    errs = T.format_errors(prediction, meta.get("excerpt_ids") or list(spans))
    gold, pred = ref["vulnerable"], pp["vulnerable"]
    gold_spans = {e["span_id"] for e in ref.get("evidence") or []} & set(spans) if gold else set()
    return {
        "group": row.get("group") or meta.get("case_id"),
        "gold": gold,
        "pred": pred,
        "format_ok": not errs,
        "format_errors": errs,
        "gold_match": bool(gold_spans & set(pp["kept_spans"])) if pred and gold_spans else None,
        **{k: pp[k] for k in ("n_quotes", "exact", "moved", "fuzzy", "dropped", "kept_strict", "kept")},
    }


def _prf(items: list[dict]) -> dict:
    tp = sum(1 for i in items if i["pred"] and i["gold"])
    fp = sum(1 for i in items if i["pred"] and not i["gold"])
    fn = sum(1 for i in items if not i["pred"] and i["gold"])
    tn = len(items) - tp - fp - fn
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": p, "recall": r, "f1": f1}


def _bootstrap_f1(items: list[dict]) -> list[float] | None:
    groups: dict[str, list[dict]] = {}
    for i in items:
        groups.setdefault(str(i.get("group")), []).append(i)
    keys = sorted(groups)
    if len(keys) < 2:
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    vals = sorted(_prf([x for _ in keys for x in groups[rng.choice(keys)]])["f1"] for _ in range(BOOTSTRAP_N))
    return [round(vals[int(0.025 * BOOTSTRAP_N)], 4), round(vals[int(0.975 * BOOTSTRAP_N) - 1], 4)]


def aggregate(per_item: list[dict]) -> dict:
    n = len(per_item)
    m = _prf(per_item)
    pos_pred = [i for i in per_item if i["pred"]]
    matchable = [i["gold_match"] for i in per_item if i["gold_match"] is not None]
    quotes = sum(i["n_quotes"] for i in per_item)
    errs: dict[str, int] = {}
    for i in per_item:
        for e in i["format_errors"]:
            errs[e] = errs.get(e, 0) + 1
    out = {
        "f1": m["f1"],
        "precision": m["precision"],
        "recall": m["recall"],
        "tp": m["tp"], "fp": m["fp"], "fn": m["fn"], "tn": m["tn"],
        "format_rate": sum(i["format_ok"] for i in per_item) / n if n else 0.0,
        "cite_secured": sum(1 for i in pos_pred if i["kept"] >= 1) / len(pos_pred) if pos_pred else None,
        "cite_secured_strict": sum(1 for i in pos_pred if i["kept_strict"] >= 1) / len(pos_pred) if pos_pred else None,
        "cite_gold_match": sum(matchable) / len(matchable) if matchable else None,
        "cite_gold_match_n": len(matchable),
        "quote_real_raw": sum(i["exact"] for i in per_item) / quotes if quotes else None,
        "quote_dropped_rate": sum(i["dropped"] for i in per_item) / quotes if quotes else None,
        "quotes_moved": sum(i["moved"] for i in per_item),
        "quotes_fuzzy": sum(i["fuzzy"] for i in per_item),
        "format_error_counts": errs,
        "fuzzy_threshold": T.FUZZY_THRESHOLD,
    }
    ci = _bootstrap_f1(per_item)
    if ci:
        out["f1_ci95"] = ci
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()}
