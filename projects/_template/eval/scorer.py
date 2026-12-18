"""프로젝트 채점기. sqw.score가 불러 쓴다. 업무에 맞게 고친 뒤 G1에서 고정한다.

기본 동작: 정답이 JSON이면 label 필드 일치와 JSON 파싱 성공률, 아니면 정규화 완전 일치.
"""
import json
import re


def _json(s):
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def score_one(prediction: str, reference: str, row: dict) -> dict:
    ref = _json(reference)
    if ref is not None:
        pred = _json(prediction)
        out = {"parse_ok": pred is not None}
        if "label" in ref:
            out["label_acc"] = bool(pred) and pred.get("label") == ref["label"]
        return out
    return {"exact": _norm(prediction) == _norm(reference)}
