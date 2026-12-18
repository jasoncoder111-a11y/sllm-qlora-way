"""로컬 채점. predictions JSONL + 프로젝트 채점기(eval/scorer.py)로 metrics JSON을 만든다. GPU 불필요.

  python -m sqw.score projects/<p>/eval/scorer.py <run_dir>/predictions/test.jsonl --out <metrics.json>
  python -m sqw.score ... --by category        # 평가 예제의 meta.category별로도 집계 (교재 p.261)

결과에는 주지표 외에 효율 지표(예제당 추론 초·생성 토큰, predictions에 있으면)를 함께 남긴다 (교재 p.255-259).

채점기 규약 (projects/<p>/eval/scorer.py):
  def score_one(prediction: str, reference: str, row: dict) -> dict      # 예제별 값(숫자/불리언)
  def aggregate(per_item: list[dict]) -> dict                          # 선택. 없으면 평균
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from pathlib import Path

from .data import read_jsonl


def load_scorer(path: str):
    spec = importlib.util.spec_from_file_location("project_scorer", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mean_agg(items: list[dict]) -> dict:
    keys = {k for it in items for k, v in it.items() if isinstance(v, (int, float, bool))}
    return {k: round(statistics.mean(float(it[k]) for it in items if k in it), 4) for k in sorted(keys)}


def efficiency(preds: list[dict]) -> dict:
    """predictions의 sec·new_tokens로 지연·길이 요약. 없으면 빈 dict."""
    out = {}
    for key, name in (("sec", "sec"), ("new_tokens", "new_tokens")):
        vals = sorted(float(p[key]) for p in preds if isinstance(p.get(key), (int, float)))
        if vals:
            out[f"{name}_mean"] = round(statistics.mean(vals), 3)
            out[f"{name}_p95"] = round(vals[min(len(vals) - 1, int(0.95 * len(vals)))], 3)
    return out


def score_file(scorer, preds: list[dict], by: str | None = None) -> dict:
    per = [{"id": p["id"], **scorer.score_one(p["prediction"], p["reference"], p)} for p in preds]
    agg = getattr(scorer, "aggregate", None) or mean_agg
    res = {"n": len(per), "metrics": agg(per), "efficiency": efficiency(preds)}
    if by:
        groups: dict[str, list[dict]] = {}
        for p, it in zip(preds, per):
            groups.setdefault(str((p.get("meta") or {}).get(by, "(없음)")), []).append(it)
        res["by_" + by] = {k: {"n": len(v), **agg(v)} for k, v in sorted(groups.items())}
    res["per_item"] = per
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scorer")
    ap.add_argument("predictions")
    ap.add_argument("--out", default=None)
    ap.add_argument("--by", default=None, help="meta의 키로 나눠 집계 (예: category, difficulty)")
    a = ap.parse_args(argv)
    res = score_file(load_scorer(a.scorer), read_jsonl(a.predictions), by=a.by)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    print(json.dumps({"n": res["n"], **res["metrics"], **res["efficiency"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
