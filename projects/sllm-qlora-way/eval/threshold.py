"""판정 문턱값 고르기 (sqw.predict_prob 결과 → 문턱값·예측 파일). GPU 불필요.

  python projects/sllm-qlora-way/eval/threshold.py <run_dir>/predictions --split valid \
      --negative_output '{"vulnerable": false, "rationale": "", "evidence": []}' \
      --curve projects/sllm-qlora-way/metrics/<run>_valid_threshold.json \
      --pred_out <run_dir>/predictions/valid.jsonl

- 문턱값 t: p_pos ≥ t인 행은 양성 답(<split>_pos.jsonl), 나머지는 negative_output.
- 후보 t: 양성 답이 모두 있는 범위의 p_pos 값들과 0.5. valid F1이 가장 높은 t, 같으면 큰 t(덜 공격적).
- 같은 valid로 고르고 재므로 valid F1은 낙관적이다. 그래서 사건 하나씩 빼고 나머지로 t를 골라
  뺀 사건에 적용한 F1(loco_f1)도 남긴다. 정렬 성능은 AUC(정답 취약 vs 비취약의 p_pos 순위).
- --fixed t를 주면 고르지 않고 그 값을 쓴다(test 채점용: valid에서 고른 값).
pred_out은 sqw.score로 공식 채점하는 입력이다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scorer as S  # noqa: E402


def read(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def auc(pairs: list[tuple[float, bool]]) -> float | None:
    pos = [p for p, g in pairs if g]
    neg = [p for p, g in pairs if not g]
    if not pos or not neg:
        return None
    s = sum((a > b) + 0.5 * (a == b) for a in pos for b in neg)
    return s / (len(pos) * len(neg))


def build(prob: list[dict], pos: dict[str, str], t: float, neg_out: str) -> list[dict]:
    out = []
    for r in prob:
        if r["p_pos"] >= t and r["id"] not in pos:
            raise ValueError(f"{r['id']}: p_pos {r['p_pos']} ≥ t {t}인데 양성 답이 없음")
        rec = {"id": r["id"], "group": r.get("group"), "prediction": pos[r["id"]] if r["p_pos"] >= t else neg_out,
               "reference": r["reference"], "p_pos": r["p_pos"]}
        if r.get("meta"):
            rec["meta"] = r["meta"]
        out.append(rec)
    return out


def items_of(preds: list[dict]) -> list[dict]:
    return [S.score_one(p["prediction"], p["reference"], p) for p in preds]


def best_t(items_by_t: dict[float, list[dict]], keep=lambda i: True) -> float:
    return max(items_by_t, key=lambda t: (S._prf([i for i in items_by_t[t] if keep(i)])["f1"], t))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pred_dir")
    ap.add_argument("--split", default="valid")
    ap.add_argument("--negative_output", required=True)
    ap.add_argument("--curve", required=True, help="문턱값별 결과·선택 근거 JSON")
    ap.add_argument("--pred_out", required=True, help="선택한 t의 predictions JSONL(sqw.score 입력)")
    ap.add_argument("--fixed", type=float, default=None)
    a = ap.parse_args(argv)

    d = Path(a.pred_dir)
    prob = read(d / f"{a.split}_prob.jsonl")
    pos = {r["id"]: r["prediction"] for r in read(d / f"{a.split}_pos.jsonl")}
    # 양성 답이 빠짐없이 있는 가장 낮은 p_pos
    floor = 0.0
    for r in sorted(prob, key=lambda r: -r["p_pos"]):
        if r["id"] not in pos:
            floor = r["p_pos"] + 1e-9
            break
    gold = {r["id"]: S.T.parse_strict(r["reference"])["vulnerable"] for r in prob}
    res = {"split": a.split, "rows": len(prob), "n_pos_generated": len(pos), "t_floor": round(floor, 6),
           "auc": auc([(r["p_pos"], gold[r["id"]]) for r in prob]),
           "mass_min": min(r.get("mass", 1.0) for r in prob)}

    if a.fixed is not None:
        cands = [a.fixed]
    else:
        cands = sorted({r["p_pos"] for r in prob if r["p_pos"] >= floor} | {0.5})
        cands = [t for t in cands if t >= floor]
    items_by_t = {t: items_of(build(prob, pos, t, a.negative_output)) for t in cands}
    curve = [{"t": t, **{k: round(v, 4) if isinstance(v, float) else v for k, v in S._prf(it).items()}}
             for t, it in items_by_t.items()]
    t = cands[0] if a.fixed is not None else best_t(items_by_t)
    res.update(threshold=t, chosen=next(c for c in curve if c["t"] == t))
    if 0.5 in items_by_t:
        res["at_0.5"] = next(c for c in curve if c["t"] == 0.5)
    if a.fixed is None:  # 사건 하나 빼고 고른 t를 그 사건에 적용
        groups = sorted({str(i["group"]) for i in items_by_t[t]})
        pooled, per = [], {}
        for g in groups:
            tg = best_t(items_by_t, keep=lambda i, g=g: str(i["group"]) != g)
            per[g] = tg
            pooled += [i for i in items_by_t[tg] if str(i["group"]) == g]
        res["loco"] = {"f1": round(S._prf(pooled)["f1"], 4), **{k: v for k, v in S._prf(pooled).items() if k in ("tp", "fp", "fn", "tn")},
                       "t_by_left_out_case": per}
    res["curve"] = curve
    Path(a.curve).parent.mkdir(parents=True, exist_ok=True)
    Path(a.curve).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(a.pred_out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.pred_out, "w", encoding="utf-8") as f:
        for p in build(prob, pos, t, a.negative_output):
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "curve"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
