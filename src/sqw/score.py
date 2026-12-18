"""로컬 채점. predictions JSONL + 프로젝트 채점기(eval/scorer.py)로 metrics JSON을 만든다. GPU 불필요.

  python -m sqw.score projects/<p>/eval/scorer.py <run_dir>/predictions/test.jsonl --out <metrics.json>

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


def score_file(scorer, preds: list[dict]) -> dict:
    per = [{"id": p["id"], **scorer.score_one(p["prediction"], p["reference"], p)} for p in preds]
    agg = getattr(scorer, "aggregate", None)
    metrics = agg(per) if agg else mean_agg(per)
    return {"n": len(per), "metrics": metrics, "per_item": per}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scorer")
    ap.add_argument("predictions")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = score_file(load_scorer(a.scorer), read_jsonl(a.predictions))
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    print(json.dumps({"n": res["n"], **res["metrics"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
