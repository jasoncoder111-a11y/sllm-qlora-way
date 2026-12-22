"""Deterministic S1/S2/S3a/S3b/S4/S5a verification and page-header overwriting."""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    DATA_PREPROCESSED_DIR,
    MODELS_DIR,
    PRINCIPLE_ORDER,
    detect_potential_person_names,
    dump_json,
    load_json,
    load_paragraphs,
    load_taxonomy,
    normalize_for_match,
    validate_file_against_schema,
)


def _quote_in_paragraph(quote: str, para_text: str) -> bool:
    """Check whether quote is a deterministic NFC + whitespace-free substring of para_text."""
    q_norm = normalize_for_match(quote)
    p_norm = normalize_for_match(para_text)
    return bool(q_norm) and q_norm in p_norm


def verify_s1(
    case_id: str,
    model_dir: Path,
    preprocessed_root: Optional[Path] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """Verify S1 raw chunk outputs, assign global F-ROOT-XXX-NNN IDs, and write s1_facts.verified.json."""
    paras = load_paragraphs(case_id, preprocessed_root)
    raw_path = model_dir / "s1_facts.raw.json"
    raw_data = load_json(raw_path)

    # Support either a single chunk payload or {"case_id": ..., "chunks": [...]}
    chunks_list = raw_data["chunks"] if isinstance(raw_data, dict) and "chunks" in raw_data else [raw_data]

    schema_errors: List[str] = []
    total_raw_facts = 0
    verified_facts: List[Dict[str, Any]] = []
    failed_quotes: List[Dict[str, Any]] = []
    seen_norm_quotes = set()
    seq = 0

    for chunk in chunks_list:
        schema_errors.extend(validate_file_against_schema(chunk, "s1_facts.schema.json"))
        for fact in chunk.get("facts", []):
            total_raw_facts += 1
            pid = fact["para_id"]
            quote = fact["quote"]
            if pid not in paras or not _quote_in_paragraph(quote, paras[pid]["text"]):
                failed_quotes.append({"para_id": pid, "quote": quote, "reason": "quote_not_substring_of_para"})
                continue
            q_key = (pid, normalize_for_match(quote))
            if q_key in seen_norm_quotes:
                continue
            seen_norm_quotes.add(q_key)
            seq += 1
            p_meta = paras[pid]
            verified_facts.append({
                "fact_id": f"F-{case_id}-{seq:03d}",
                "para_id": pid,
                "pdf_page": p_meta["pdf_page"],
                "print_page": p_meta["print_page"],
                "section": p_meta["section"],
                "quote": quote,
                "kind": fact["kind"],
                "actor_role": fact["actor_role"],
                "time_text": fact["time_text"],
                "label": fact["label"],
            })

    fail_ratio = (len(failed_quotes) / total_raw_facts) if total_raw_facts else 0.0
    passed = (len(schema_errors) == 0) and (fail_ratio <= 0.10) and (len(verified_facts) > 0)

    out = {
        "case_id": case_id,
        "total_raw_facts": total_raw_facts,
        "verified_fact_count": len(verified_facts),
        "failed_quote_count": len(failed_quotes),
        "failure_ratio": round(fail_ratio, 4),
        "schema_errors": schema_errors,
        "failed_quotes": failed_quotes,
        "facts": verified_facts,
    }
    dump_json(model_dir / "s1_facts.verified.json", out)
    return passed, out


def verify_s2(case_id: str, model_dir: Path) -> Tuple[bool, Dict[str, Any]]:
    """Verify S2 cause structure against verified S1 facts."""
    s1_data = load_json(model_dir / "s1_facts.verified.json")
    s2_data = load_json(model_dir / "s2_causes.json")
    fact_map = {f["fact_id"]: f for f in s1_data["facts"]}

    errors = validate_file_against_schema(s2_data, "s2_causes.schema.json")
    warnings: List[str] = []

    if s2_data.get("case_id") != case_id:
        errors.append(f"case_id mismatch: {s2_data.get('case_id')} != {case_id}")

    # Check meta_fact_ids, timeline, barriers, tech_notes, not_determined
    for fid in s2_data.get("case_meta", {}).get("meta_fact_ids", []):
        if fid not in fact_map:
            errors.append(f"case_meta references missing fact_id {fid}")

    for block_name in ("timeline", "barriers", "tech_notes", "not_determined"):
        for item in s2_data.get(block_name, []):
            for fid in item.get("fact_ids", []):
                if fid not in fact_map:
                    errors.append(f"{block_name} references missing fact_id {fid}")

    causes = s2_data.get("causes", [])
    type_counts = Counter(c["type"] for c in causes)
    if type_counts["direct"] > 3:
        errors.append(f"direct causes {type_counts['direct']} > 3")
    if type_counts["root"] > 3:
        errors.append(f"root causes {type_counts['root']} > 3")
    if type_counts["contributing"] > 5:
        errors.append(f"contributing causes {type_counts['contributing']} > 5")

    inferred_count = 0
    for c in causes:
        if c["origin"] == "report_stated":
            rfid = c.get("report_wording_fact_id")
            if not rfid or rfid not in fact_map or fact_map[rfid]["kind"] != "finding":
                errors.append(f"{c['id']}: report_stated requires report_wording_fact_id with kind=finding")
        else:
            inferred_count += 1
        if c["type"] == "root" and len(c.get("why_chain", [])) < 2:
            errors.append(f"{c['id']}: root cause requires why_chain >= 2 steps")
        for fid in c.get("fact_ids", []):
            if fid not in fact_map:
                errors.append(f"{c['id']}: missing fact_id {fid}")
        for step in c.get("why_chain", []):
            for fid in step.get("fact_ids", []):
                if fid not in fact_map:
                    errors.append(f"{c['id']} step {step.get('step')}: missing fact_id {fid}")

    if causes and inferred_count > len(causes) / 2:
        warnings.append(f"analyst_inferred_over_half ({inferred_count}/{len(causes)})")

    name_hits = detect_potential_person_names(str(s2_data))
    if name_hits:
        warnings.append(f"potential_person_names: {name_hits}")

    result = {
        "case_id": case_id,
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "cause_counts": dict(type_counts),
        "inferred_ratio": round(inferred_count / len(causes), 4) if causes else 0.0,
    }
    return result["passed"], result


def verify_s3b(
    case_id: str,
    model_dir: Path,
    preprocessed_root: Optional[Path] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """Verify S3a + S3b, overwrite page/section from S0 headers, and emit S5a report."""
    paras = load_paragraphs(case_id, preprocessed_root)
    _, ordered_codes, attr_meta = load_taxonomy()

    s2_data = load_json(model_dir / "s2_causes.json")
    valid_cause_ids = {c["id"] for c in s2_data.get("causes", [])}

    s3a_path = model_dir / "s3a_principles.json"
    s3a_data = load_json(s3a_path) if s3a_path.exists() else None
    s3a_verdicts: Dict[str, str] = {}
    s3a_errors: List[str] = []
    if s3a_data is not None:
        s3a_errors = validate_file_against_schema(s3a_data, "s3a_principle.schema.json")
        s3a_codes = [p["principle"] for p in s3a_data.get("principles", [])]
        if s3a_codes != list(PRINCIPLE_ORDER):
            s3a_errors.append("S3a principles must appear once each in canonical order")
        s3a_verdicts = {p["principle"]: p["verdict"] for p in s3a_data.get("principles", [])}

    s1_data = load_json(model_dir / "s1_facts.verified.json")
    corrective_para_ids = {f["para_id"] for f in s1_data["facts"] if f["kind"] == "corrective"}

    s3b_raw = load_json(model_dir / "s3b_attributes.json")
    schema_errors = validate_file_against_schema(s3b_raw, "s3b_attributes.schema.json") + s3a_errors

    attrs = s3b_raw.get("attributes", [])
    attr_codes = [a.get("attribute") for a in attrs]
    if attr_codes != ordered_codes:
        schema_errors.append("S3b attributes must contain all 40 codes in exact canonical order")

    quote_failures: List[str] = []
    id_failures: List[str] = []
    rule_failures: List[str] = []
    header_overwrites = 0
    quote_reuse_counter: Counter[str] = Counter()
    weak_count = 0
    weak_with_only_corrective = 0
    verified_attrs: List[Dict[str, Any]] = []

    for item in attrs:
        item_copy = dict(item)
        code = item_copy["attribute"]
        dec = item_copy["decision"]
        ev_list: List[Dict[str, Any]] = []
        distinct_ev_paras = set()
        ev_all_corrective = bool(item_copy.get("evidence"))

        for ev in item_copy.get("evidence", []):
            ev_copy = dict(ev)
            pid = ev_copy["para_id"]
            quote = ev_copy["quote"]
            if pid not in paras or not _quote_in_paragraph(quote, paras[pid]["text"]):
                quote_failures.append(f"{code}: evidence quote mismatch at {pid}")
                continue
            p_meta = paras[pid]
            if (
                ev_copy.get("section") != p_meta["section"]
                or ev_copy.get("print_page") != p_meta["print_page"]
                or ev_copy.get("pdf_page") != p_meta["pdf_page"]
            ):
                header_overwrites += 1
            ev_copy["section"] = p_meta["section"]
            ev_copy["print_page"] = p_meta["print_page"]
            ev_copy["pdf_page"] = p_meta["pdf_page"]
            ev_list.append(ev_copy)
            distinct_ev_paras.add(pid)
            quote_reuse_counter[f"{pid}:{normalize_for_match(quote)[:60]}"] += 1
            if pid not in corrective_para_ids:
                ev_all_corrective = False

        cev_list: List[Dict[str, Any]] = []
        for cev in item_copy.get("counter_evidence", []):
            pid = cev["para_id"]
            quote = cev["quote"]
            if pid not in paras or not _quote_in_paragraph(quote, paras[pid]["text"]):
                quote_failures.append(f"{code}: counter_evidence quote mismatch at {pid}")
                continue
            cev_list.append(dict(cev))

        for cid in item_copy.get("cause_ids", []):
            if cid not in valid_cause_ids:
                id_failures.append(f"{code}: unknown cause_id {cid}")

        reason = item_copy.get("reason", "").strip()
        if len(reason) < 10 or reason in ("근거가 없다", "근거가 없다.", "해당 없음"):
            rule_failures.append(f"{code}: reason must explain what was checked (R9)")

        if dec == "weak":
            weak_count += 1
            if not ev_list:
                rule_failures.append(f"{code}: weak requires >=1 verified evidence quote (R1)")
            if not item_copy.get("cause_ids"):
                rule_failures.append(f"{code}: weak requires >=1 cause_id (R1)")
            if item_copy.get("evidence_level") == "none":
                rule_failures.append(f"{code}: weak cannot have evidence_level='none'")
            if item_copy.get("evidence_level") == "inferred" and len(distinct_ev_paras) < 2:
                rule_failures.append(f"{code}: inferred weak requires >=2 distinct para_id quotes (R2)")
            if item_copy.get("basis") != "n/a":
                rule_failures.append(f"{code}: weak must use basis='n/a'")
            if ev_all_corrective and ev_list:
                weak_with_only_corrective += 1
        elif dec == "not_weak":
            if item_copy.get("basis") not in ("reviewed_ok", "not_covered"):
                rule_failures.append(f"{code}: not_weak requires basis reviewed_ok or not_covered (R3)")
        elif dec == "insufficient":
            if item_copy.get("basis") not in ("n/a", "not_covered", "reviewed_ok"):
                rule_failures.append(f"{code}: invalid basis for insufficient")

        item_copy["evidence"] = ev_list
        item_copy["counter_evidence"] = cev_list
        verified_attrs.append(item_copy)

    # Check S3a vs S3b principle consistency
    principle_weak_map: Dict[str, bool] = {p: False for p in PRINCIPLE_ORDER}
    for item in verified_attrs:
        p_code = attr_meta[item["attribute"]]["principle"]
        if item["decision"] == "weak":
            principle_weak_map[p_code] = True

    principle_mismatch: List[str] = []
    for p_code, s3a_v in s3a_verdicts.items():
        has_weak = principle_weak_map[p_code]
        if (s3a_v == "weak" and not has_weak) or (s3a_v != "weak" and has_weak):
            principle_mismatch.append(f"{p_code}:s3a={s3a_v},s3b_has_weak={has_weak}")

    reused_gt3 = [k for k, cnt in quote_reuse_counter.items() if cnt > 3]
    corrective_bias = weak_count > 0 and (weak_with_only_corrective / weak_count) > 0.3

    passed = len(schema_errors) == 0 and len(quote_failures) == 0 and len(id_failures) == 0 and len(rule_failures) == 0

    s5a_report = {
        "passed": passed,
        "quote_failures": quote_failures,
        "header_overwrites": header_overwrites,
        "id_failures": id_failures,
        "rule_failures": rule_failures,
        "flags": {
            "weak_count": weak_count,
            "overselect_low": weak_count < 3,
            "overselect_high": weak_count > 15,
            "quote_reuse_gt3": reused_gt3,
            "corrective_bias": corrective_bias,
            "principle_mismatch": principle_mismatch,
        },
    }

    verified_s3b = {
        "case_id": case_id,
        "model": s3b_raw.get("model", "gemini"),
        "attributes": verified_attrs,
    }
    dump_json(model_dir / "s3b_attributes.verified.json", verified_s3b)
    dump_json(model_dir / "s5a_verify.json", {"case_id": case_id, "model": verified_s3b["model"], "s5a_deterministic": s5a_report})
    return passed, s5a_report


def verify_all(case_id: str, model_dir: Path, preprocessed_root: Optional[Path] = None) -> Tuple[bool, Dict[str, Any]]:
    """Run S1 -> S2 -> S3b verification in sequence."""
    s1_ok, s1_res = verify_s1(case_id, model_dir, preprocessed_root)
    s2_ok, s2_res = verify_s2(case_id, model_dir)
    s3_ok, s3_res = verify_s3b(case_id, model_dir, preprocessed_root)
    overall = s1_ok and s2_ok and s3_ok
    return overall, {"s1": s1_res, "s2": s2_res, "s5a": s3_res}


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic verification for S1/S2/S3b.")
    parser.add_argument("stage", choices=["s1", "s2", "s3b", "all"])
    parser.add_argument("--case", required=True, help="Queue ID (e.g. ROOT-001)")
    parser.add_argument("--model", default="gemini", choices=["gemini", "claude", "chatgpt"])
    parser.add_argument("--preprocessed-root", type=Path, default=DATA_PREPROCESSED_DIR)
    args = parser.parse_args()

    model_dir = MODELS_DIR / args.model / "cases" / args.case
    if args.stage == "s1":
        ok, res = verify_s1(args.case, model_dir, args.preprocessed_root)
    elif args.stage == "s2":
        ok, res = verify_s2(args.case, model_dir)
    elif args.stage == "s3b":
        ok, res = verify_s3b(args.case, model_dir, args.preprocessed_root)
    else:
        ok, res = verify_all(args.case, model_dir, args.preprocessed_root)

    if args.stage == "all":
        summary = {
            "case_id": args.case,
            "s1_ok": res["s1"]["verified_fact_count"],
            "s1_failed": res["s1"]["failed_quote_count"],
            "s2_ok": res["s2"]["passed"],
            "s2_errors": res["s2"]["errors"],
            "s5a_passed": res["s5a"]["passed"],
            "s5a_weak_count": res["s5a"]["flags"]["weak_count"],
            "s5a_errors": res["s5a"]["quote_failures"] + res["s5a"]["id_failures"] + res["s5a"]["rule_failures"],
        }
        print(json_dumps(summary))
    else:
        print(json_dumps(res))
    return 0 if ok else 1


def json_dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    raise SystemExit(main())
