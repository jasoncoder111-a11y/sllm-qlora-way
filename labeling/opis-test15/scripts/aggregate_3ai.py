"""Aggregate Gemini/Claude/ChatGPT 40-attribute reviews using 3-AI consensus rules."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from common import (
    GOLD_DIR,
    SET_GOLD_DIR,
    MODELS_DIR,
    RARE_ATTRIBUTES,
    dump_json,
    load_drive_sources,
    load_json,
    load_effective_s5b,
    load_taxonomy,
)


def _load_optional(path: Path) -> Optional[Dict[str, Any]]:
    return load_json(path) if path.exists() else None


def adjudicate_row(
    case_id: str,
    attr_code: str,
    model_rows: Dict[str, Optional[Dict[str, Any]]],
    model_s5a_passed: Dict[str, bool],
    s5b_flagged_attrs: Dict[str, Dict[str, Dict[str, Any]]],
    expert_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute consensus status and QLoRA grade/weight for one (case_id, attribute) pair."""
    votes = {m: (model_rows[m]['decision'] if model_rows.get(m) else None)
             for m in ('gemini', 'claude', 'chatgpt')}
    completed = sum(v is not None for v in votes.values())
    weak = sum(v == 'weak' for v in votes.values())
    non_weak = sum(v == 'not_weak' for v in votes.values())
    failed = [m for m, v in votes.items() if v is not None and not model_s5a_passed.get(m, False)]
    flagged = [m for m in votes if s5b_flagged_attrs.get(m, {}).get(attr_code, {}).get(
        'effective_route', s5b_flagged_attrs.get(m, {}).get(attr_code, {}).get('route')) in ('s6_queue', 'retry_s3b')]
    quote = next((r['evidence'][0]['quote'] for m, r in model_rows.items()
                  if r and r['decision'] == 'weak' and model_s5a_passed.get(m, False) and r.get('evidence')), None)

    def result(status, grade, weight, expert, note):
        return dict(case_id=case_id, attribute=attr_code, votes=votes, weak_votes=weak,
                    completed_models=completed, final_status=status, grade=grade,
                    loss_weight=weight, deciding_quote=quote if weak else None,
                    expert_required=expert, qlora_sft_v1_ready=grade in ('A', 'B'), note=note)

    # A human override remains separate from an author's response to an audit.
    if expert_override is not None:
        dec = expert_override['decision']
        if dec in ('weak', 'not_weak'):
            out = result('CONFIRMED_WEAK' if dec == 'weak' else 'CONFIRMED_NOT_WEAK', 'A', 1.0, False, '전문가 확정')
            out['deciding_quote'] = expert_override.get('deciding_quote') or quote if dec == 'weak' else None
            return out
        return result('MASKED_INSUFFICIENT', 'X', 0.0, True, '전문가 보류(학습 마스크)')
    if failed or flagged:
        return result('MASKED_INSUFFICIENT', 'X', 0.0, True,
                      '검증 실패 또는 미해결 감사 이견(학습 마스크): ' + ','.join(failed + flagged))
    if completed < 3:
        return result('PENDING_MULTI_AI', 'C' if completed else 'X', 0.0, True,
                      f'다중 AI 미제출({completed}/3 완료)')
    # An insufficient answer is an abstention, never an implicit negative vote.
    if weak >= 2:
        return result('CONFIRMED_WEAK', 'B', 1.0, False, f'3-AI {weak}/3 취약 확정')
    if weak == 0 and non_weak >= 2:
        reviewed = any(r and r['decision'] == 'not_weak' and r['basis'] == 'reviewed_ok' for r in model_rows.values())
        return result('CONFIRMED_NOT_WEAK', 'B', 1.0 if reviewed else 0.5, False, '3-AI 취약 0표·명시적 비취약 2표 이상')
    if weak == 1:
        # A missing judgment is different from three submitted but inconclusive judgments.
        return result('EXPERT_REVIEW', 'C' if non_weak == 2 else 'X', 0.0, True,
                      '취약 1표: 전문가 직접 검토' + ('; 근거 부족 혼재(학습 마스크)' if non_weak < 2 else ''))
    return result('MASKED_INSUFFICIENT', 'X', 0.0, True, '근거 부족 다수: 비취약으로 간주하지 않음(학습 마스크)')


def aggregate_all(
    models_root: Path = MODELS_DIR,
    gold_root: Path = SET_GOLD_DIR,
) -> Dict[str, Any]:
    """Build Nx40=1,520 row consensus matrix and expert review queue."""
    registry = load_drive_sources()
    _, ordered_codes, attr_meta = load_taxonomy()

    matrix_rows: List[Dict[str, Any]] = []
    expert_queue: List[Dict[str, Any]] = []
    status_counter: Counter[str] = Counter()
    grade_counter: Counter[str] = Counter()
    model_completed_cases: Counter[str] = Counter()

    for case in registry["cases"]:
        qid = case["queue_id"]
        model_attrs: Dict[str, Dict[str, Dict[str, Any]]] = {}
        model_s5a: Dict[str, bool] = {}
        model_s5b: Dict[str, Dict[str, Dict[str, Any]]] = {}

        for m in ("gemini", "claude", "chatgpt"):
            cdir = models_root / m / "cases" / qid
            s3b = _load_optional(cdir / "s3b_attributes.verified.json")
            s5a = _load_optional(cdir / "s5a_verify.json")
            s5b = _load_optional(cdir / "s5b_audit.json")
            if s3b is not None:
                model_completed_cases[m] += 1
                model_attrs[m] = {a["attribute"]: a for a in s3b["attributes"]}
                model_s5a[m] = bool(s5a and s5a.get("s5a_deterministic", {}).get("passed"))
                if s5b is not None:
                    model_s5b[m] = load_effective_s5b(cdir)
                else:
                    model_s5b[m] = {}
            else:
                model_attrs[m] = {}
                model_s5a[m] = False
                model_s5b[m] = {}

        expert_file = gold_root / "experts" / f"{qid}.json"
        expert_data = _load_optional(expert_file) or {}

        for code in ordered_codes:
            per_model_row = {m: model_attrs[m].get(code) for m in ("gemini", "claude", "chatgpt")}
            res = adjudicate_row(
                qid,
                code,
                per_model_row,
                model_s5a,
                model_s5b,
                expert_override=expert_data.get(code),
            )
            res["review_key"] = f"{qid}-{code}"
            res["event_id"] = case["event_id"]
            res["principle"] = attr_meta[code]["principle"]
            res["attribute_name"] = attr_meta[code]["name"]
            res["is_rare_attribute"] = code in RARE_ATTRIBUTES
            matrix_rows.append(res)
            status_counter[res["final_status"]] += 1
            grade_counter[res["grade"]] += 1

            # Populate expert queue for S5b flags, split 1-votes, insufficient, or rare positives
            s5b_flags = [
                f"{m}:{model_s5b[m][code]['support_level']}"
                for m in ("gemini", "claude", "chatgpt")
                if code in model_s5b[m] and model_s5b[m][code].get("effective_route", model_s5b[m][code].get("route")) != "pass"
            ]
            if (
                res["final_status"] in ("EXPERT_REVIEW", "MASKED_INSUFFICIENT")
                or res["expert_required"]
                or s5b_flags
                or (res["is_rare_attribute"] and res["weak_votes"] > 0)
            ):
                priority = (
                    1
                    if s5b_flags
                    else (2 if res["final_status"] == "EXPERT_REVIEW" else (3 if res["is_rare_attribute"] else 4))
                )
                expert_queue.append({
                    "priority": priority,
                    "review_key": res["review_key"],
                    "case_id": qid,
                    "event_id": case["event_id"],
                    "attribute": code,
                    "attribute_name": res["attribute_name"],
                    "votes": res["votes"],
                    "final_status": res["final_status"],
                    "s5b_flags": s5b_flags,
                    "deciding_quote": res["deciding_quote"],
                })

    expert_queue.sort(key=lambda x: (x["priority"], x["case_id"], x["attribute"]))
    matrix_doc = {
        "schema_version": "1.0",
        "approved": False,
        "can_ship": False,
        "total_cases": len(registry["cases"]),
        "total_rows": len(matrix_rows),
        "model_completed_cases": dict(model_completed_cases),
        "status_counts": dict(status_counter),
        "grade_counts": dict(grade_counter),
        "rows": matrix_rows,
    }
    queue_doc = {
        "schema_version": "1.0",
        "approved": False,
        "can_ship": False,
        "total_queue_items": len(expert_queue),
        "items": expert_queue,
    }
    dump_json(gold_root / "consensus" / "three_ai_matrix.json", matrix_doc)
    dump_json(gold_root / "consensus" / "expert_queue.json", queue_doc)
    return matrix_doc


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggregate 3-AI reviews into 1,520-row consensus matrix.")
    parser.parse_args()
    res = aggregate_all()
    print(
        f"Aggregated {res['total_rows']} rows | completed={res['model_completed_cases']} | "
        f"status={res['status_counts']} | grades={res['grade_counts']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
