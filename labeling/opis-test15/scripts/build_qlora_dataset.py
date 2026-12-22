"""Build QLoRA gold datasets (T-A, T-P, T-C, T-F) with BM25 excerpts and strict leakage guards."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    DATA_PREPROCESSED_DIR,
    GOLD_DIR,
    INDEX_DIR,
    MODELS_DIR,
    PRINCIPLE_ORDER,
    RARE_ATTRIBUTES,
    dump_json,
    dump_jsonl,
    estimate_tokens,
    load_drive_sources,
    IS_HOLDOUT,
    REGISTRY_NAME,
    is_holdout_case,
    load_json,
    load_jsonl,
    load_paragraphs,
    load_taxonomy,
    normalize_for_match,
    validate_file_against_schema,
)

MAX_SEQ_TOKENS = 3072
EXCERPT_MIN_TOKENS = 1536
EXCERPT_MAX_TOKENS = 2048

_TA_SYSTEM = (
    "당신은 한국수력원자력(KHNP) 원자력안전문화 10원칙·40속성 기준으로 원전 사건조사보고서를 판정하는 전문가입니다.\n"
    "주어진 속성 정의 1개와 보고서 발췌만 사용하여 이 사건에서 해당 속성이 취약(vulnerable=true)했는지 판정하세요.\n"
    "- 보고서 본문에서 속성 정의에 반하는 행동·조건을 글자 그대로 인용할 수 있고 사건 원인과 연결될 때만 vulnerable=true로 답합니다.\n"
    "- 사건 발생 자체·결과·사후 개선조치만으로는 취약 근거로 삼지 않습니다.\n"
    "- 반드시 JSON 하나({\"vulnerable\": bool, \"rationale\": str, \"evidence\": [{\"span_id\": str, \"quote\": str}]})만 출력하세요."
)

_TP_SYSTEM = (
    "당신은 KHNP 원자력안전문화 10원칙 기준으로 원전 사건조사보고서를 판정하는 전문가입니다.\n"
    "주어진 원칙 정의 1개와 보고서 발췌만 사용하여 해당 원칙에 취약성이 있었는지 JSON으로 답하세요."
)

_TC_SYSTEM = (
    "당신은 원자력 사건조사 전문가입니다. 주어진 보고서 원인분석 발췌만 사용하여 보고서가 명시한 원인(report_stated)을 JSON으로 추출하세요."
)

_TF_SYSTEM = (
    "당신은 원자력발전소 사건조사보고서에서 사실을 추출하는 기록 담당자입니다. 발췌에서 글자 그대로의 인용(200자 이내)과 para_id를 JSON으로 출력하세요."
)


def tokenize_korean(text: str) -> List[str]:
    """Tokenize Korean/alphanumeric text into word tokens + Hangul character bigrams."""
    words = re.findall(r"[가-힣a-zA-Z0-9]+", text.lower())
    tokens: List[str] = []
    for w in words:
        tokens.append(w)
        if len(w) >= 2 and any("\uac00" <= ch <= "\ud7a3" for ch in w):
            for i in range(len(w) - 1):
                tokens.append(w[i : i + 2])
    return tokens


def rank_paragraphs_bm25(query: str, paragraphs: List[Dict[str, Any]]) -> List[Tuple[float, Dict[str, Any]]]:
    """Rank case paragraphs by BM25 similarity to the attribute/principle query."""
    if not paragraphs:
        return []
    q_tokens = tokenize_korean(query)
    docs_tokens = [tokenize_korean(p["text"]) for p in paragraphs]
    n_docs = len(paragraphs)
    avgdl = sum(len(dt) for dt in docs_tokens) / max(1, n_docs)

    df: Counter[str] = Counter()
    for dt in docs_tokens:
        for tok in set(dt):
            df[tok] += 1

    k1 = 1.5
    b = 0.75
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for p, dt in zip(paragraphs, docs_tokens):
        tf = Counter(dt)
        dl = len(dt)
        score = 0.0
        for q in q_tokens:
            if q not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
            freq = tf[q]
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))
        scored.append((score, p))

    scored.sort(key=lambda item: (-item[0], item[1]["pdf_page"], item[1]["para_id"]))
    return scored


def select_excerpt_paragraphs(
    query: str,
    paragraphs_list: List[Dict[str, Any]],
    required_para_ids: List[str],
    budget_tokens: int = EXCERPT_MAX_TOKENS,
) -> Tuple[str, Dict[str, float]]:
    """Build bounded excerpt including required evidence paragraphs first so quotes stay within first 600 chars."""
    para_map = {p["para_id"]: p for p in paragraphs_list}
    selected: List[Dict[str, Any]] = []
    seen = set()

    # Include evidence paragraphs first so primary evidence quote appears near the top (<= 600 chars)
    for pid in required_para_ids:
        if pid in para_map and pid not in seen:
            selected.append(para_map[pid])
            seen.add(pid)

    ranked = rank_paragraphs_bm25(query, paragraphs_list)
    bm25_scores = {p["para_id"]: sc for sc, p in ranked}
    tok_used = sum(estimate_tokens(f"{p['header']} {p['text']}") for p in selected)

    for _score, p in ranked:
        pid = p["para_id"]
        if pid in seen:
            continue
        p_tok = estimate_tokens(f"{p['header']} {p['text']}")
        if tok_used + p_tok > budget_tokens and tok_used >= EXCERPT_MIN_TOKENS:
            break
        if tok_used + p_tok > budget_tokens and selected:
            break
        selected.append(p)
        seen.add(pid)
        tok_used += p_tok

    rendered = "\n\n".join(f"{p['header']} {p['text']}" for p in selected)
    return rendered, bm25_scores


def build_ta_examples(
    case_id: str,
    split: str,
    paragraphs_list: List[Dict[str, Any]],
    s3b_data: Dict[str, Any],
    s5a_passed: bool,
    consensus_by_key: Dict[str, Dict[str, Any]],
    s5b_by_attr: Dict[str, Dict[str, Any]],
    attr_meta: Dict[str, Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Build T-A (attribute judgment) examples obeying max_seq <= 3,072 and negative sampling rules."""
    rows_out: List[Dict[str, Any]] = []
    stats = {"masked_insufficient": 0, "positives": 0, "negatives": 0, "s5b_hard_negatives": 0}
    if not s5a_passed:
        stats["masked_insufficient"] += len(s3b_data["attributes"])
        return rows_out, stats

    weak_principles = {
        attr_meta[a["attribute"]]["principle"]
        for a in s3b_data["attributes"]
        if a["decision"] == "weak"
    }

    for row in s3b_data["attributes"]:
        code = row["attribute"]
        dec = row["decision"]
        if dec == "insufficient":
            stats["masked_insufficient"] += 1
            continue

        cons = consensus_by_key.get(f"{case_id}-{code}", {})
        grade = cons.get("grade", "C")
        if grade == "X" or (cons and not cons.get("qlora_sft_v1_ready", False)):
            stats["masked_insufficient"] += 1
            continue
        # A Gemini rationale cannot be relabeled as the opposite majority decision.
        final = cons.get("final_status")
        if ((final == "CONFIRMED_WEAK" and dec != "weak") or
                (final == "CONFIRMED_NOT_WEAK" and dec != "not_weak")):
            stats["masked_insufficient"] += 1
            continue

        meta = attr_meta[code]
        query = f"{code} {meta['name']} {meta['definition']}"
        ev_list = row.get("evidence", []) if dec == "weak" else []
        required_pids = [ev["para_id"] for ev in ev_list]

        excerpt_text, bm25_scores = select_excerpt_paragraphs(query, paragraphs_list, required_pids)
        user_msg = (
            f"[사건] {case_id}\n"
            f"[평가 속성] {code} ({meta['name']}): {meta['definition']}\n\n"
            f"[보고서 발췌]\n{excerpt_text}\n\n"
            f"[과제] 위 발췌만을 근거로 {code} 속성의 취약 여부를 JSON으로 판정하세요."
        )

        # Student target excludes counter_evidence, confidence, evidence_level
        target_json = {
            "vulnerable": dec == "weak",
            "rationale": row["reason"],
            "evidence": [{"span_id": ev["para_id"], "quote": ev["quote"]} for ev in ev_list],
        }
        assistant_msg = json.dumps(target_json, ensure_ascii=False)
        total_tok = estimate_tokens(_TA_SYSTEM) + estimate_tokens(user_msg) + estimate_tokens(assistant_msg) + 80

        # Ensure max_seq <= 3,072 by trimming trailing excerpt paragraphs if needed
        if total_tok > MAX_SEQ_TOKENS:
            parts = excerpt_text.split("\n\n")
            while len(parts) > 1 and total_tok > MAX_SEQ_TOKENS:
                parts.pop()
                excerpt_text = "\n\n".join(parts)
                user_msg = (
                    f"[사건] {case_id}\n"
                    f"[평가 속성] {code} ({meta['name']}): {meta['definition']}\n\n"
                    f"[보고서 발췌]\n{excerpt_text}\n\n"
                    f"[과제] 위 발췌만을 근거로 {code} 속성의 취약 여부를 JSON으로 판정하세요."
                )
                total_tok = estimate_tokens(_TA_SYSTEM) + estimate_tokens(user_msg) + estimate_tokens(assistant_msg) + 80

        quote_in_600: Optional[bool] = None
        if dec == "weak" and ev_list:
            q0 = normalize_for_match(ev_list[0]["quote"])
            head_norm = normalize_for_match(excerpt_text[:900])
            quote_in_600 = q0 in head_norm

        is_hard_neg = False
        if dec == "not_weak":
            s5b_it = s5b_by_attr.get(code)
            same_weak_p = meta["principle"] in weak_principles
            top_bm25 = max(bm25_scores.values()) if bm25_scores else 0.0
            is_hard_neg = bool(s5b_it) or same_weak_p or top_bm25 > 3.0
            if s5b_it:
                stats["s5b_hard_negatives"] += 1
            stats["negatives"] += 1
            loss_weight = 1.0 if row["basis"] == "reviewed_ok" else 0.5
        else:
            stats["positives"] += 1
            loss_weight = float(cons.get("loss_weight", 1.0))

        ex = {
            "example_id": f"TA-{case_id}-{code}",
            "task": "T-A",
            "case_id": case_id,
            "split": split,
            "attribute": code,
            "principle": meta["principle"],
            "grade": grade,
            "loss_weight": loss_weight,
            "is_hard_negative": is_hard_neg,
            "is_rare_attribute": code in RARE_ATTRIBUTES,
            "qlora_sft_v1_eligible": grade in ("A", "B"),
            "token_estimate": total_tok,
            "quote_within_600_chars": quote_in_600,
            "messages": [
                {"role": "system", "content": _TA_SYSTEM},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": assistant_msg},
            ],
            "target_json": target_json,
        }
        errs = validate_file_against_schema(ex, "qlora_example.schema.json")
        if errs:
            raise ValueError(f"QLoRA T-A schema failure for {ex['example_id']}: {errs}")
        rows_out.append(ex)
    return rows_out, stats


def build_tp_examples(
    case_id: str,
    split: str,
    paragraphs_list: List[Dict[str, Any]],
    s3b_data: Dict[str, Any],
    tax_data: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Build T-P (principle rollup judgment) examples."""
    rows_out: List[Dict[str, Any]] = []
    by_principle: Dict[str, List[Dict[str, Any]]] = {p: [] for p in PRINCIPLE_ORDER}
    p_defs = {p["code"]: p for p in tax_data["principles"]}

    for a in s3b_data["attributes"]:
        for pcode, pinfo in p_defs.items():
            if any(pa["code"] == a["attribute"] for pa in pinfo["attributes"]):
                by_principle[pcode].append(a)
                break

    for pcode in PRINCIPLE_ORDER:
        alist = by_principle[pcode]
        if all(a["decision"] == "insufficient" for a in alist):
            continue
        weak_attrs = [a for a in alist if a["decision"] == "weak"]
        vulnerable = len(weak_attrs) > 0
        req_pids = [ev["para_id"] for a in weak_attrs for ev in a.get("evidence", [])]
        pinfo = p_defs[pcode]
        query = f"{pcode} {pinfo['definition']}"
        excerpt_text, _ = select_excerpt_paragraphs(query, paragraphs_list, req_pids)
        user_msg = (
            f"[사건] {case_id}\n"
            f"[평가 원칙] {pcode}: {pinfo['definition']}\n\n"
            f"[보고서 발췌]\n{excerpt_text}\n\n"
            f"[과제] 위 원칙에 해당하는 취약성이 이 사건에서 나타났는지 JSON으로 판정하세요."
        )
        target = {
            "principle": pcode,
            "vulnerable": vulnerable,
            "weak_attributes": [a["attribute"] for a in weak_attrs],
        }
        assistant_msg = json.dumps(target, ensure_ascii=False)
        tok = estimate_tokens(_TP_SYSTEM) + estimate_tokens(user_msg) + estimate_tokens(assistant_msg) + 60
        rows_out.append({
            "example_id": f"TP-{case_id}-{pcode}",
            "task": "T-P",
            "case_id": case_id,
            "split": split,
            "attribute": None,
            "principle": pcode,
            "grade": "C",
            "loss_weight": 1.0 if vulnerable else 0.7,
            "is_hard_negative": False,
            "is_rare_attribute": False,
            "qlora_sft_v1_eligible": False,
            "token_estimate": min(MAX_SEQ_TOKENS, tok),
            "quote_within_600_chars": None,
            "messages": [
                {"role": "system", "content": _TP_SYSTEM},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": assistant_msg},
            ],
            "target_json": target,
        })
    return rows_out


def build_tc_and_tf_examples(
    case_id: str,
    split: str,
    paragraphs_list: List[Dict[str, Any]],
    s1_data: Dict[str, Any],
    s2_data: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build T-C (report_stated causes) and T-F (verified S1 facts) optional examples."""
    tc_rows: List[Dict[str, Any]] = []
    tf_rows: List[Dict[str, Any]] = []
    fact_map = {f["fact_id"]: f for f in s1_data["facts"]}

    stated_causes = [c for c in s2_data.get("causes", []) if c["origin"] == "report_stated"]
    if stated_causes:
        req_pids = [
            fact_map[c["report_wording_fact_id"]]["para_id"]
            for c in stated_causes
            if c.get("report_wording_fact_id") in fact_map
        ]
        excerpt_text, _ = select_excerpt_paragraphs("원인 직접원인 근본원인 기여원인 결론", paragraphs_list, req_pids, budget_tokens=1800)
        user_msg = f"[사건] {case_id}\n\n[원인분석 발췌]\n{excerpt_text}\n\n[과제] 보고서가 명시한 원인을 JSON으로 도출하세요."
        target = {
            "causes": [
                {
                    "type": c["type"],
                    "statement": c["statement"],
                    "evidence": [
                        {
                            "span_id": fact_map[c["report_wording_fact_id"]]["para_id"],
                            "quote": fact_map[c["report_wording_fact_id"]]["quote"],
                        }
                    ] if c.get("report_wording_fact_id") in fact_map else [],
                }
                for c in stated_causes
            ]
        }
        assistant_msg = json.dumps(target, ensure_ascii=False)
        tok = estimate_tokens(_TC_SYSTEM) + estimate_tokens(user_msg) + estimate_tokens(assistant_msg) + 60
        if tok <= MAX_SEQ_TOKENS:
            tc_rows.append({
                "example_id": f"TC-{case_id}",
                "task": "T-C",
                "case_id": case_id,
                "split": split,
                "attribute": None,
                "principle": None,
                "grade": "B",
                "loss_weight": 1.0,
                "is_hard_negative": False,
                "is_rare_attribute": False,
                "qlora_sft_v1_eligible": True,
                "token_estimate": tok,
                "quote_within_600_chars": None,
                "messages": [
                    {"role": "system", "content": _TC_SYSTEM},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": assistant_msg},
                ],
                "target_json": target,
            })

    # T-F: group verified facts per paragraph window (<= 1,800 tokens)
    para_to_facts: Dict[str, List[Dict[str, Any]]] = {}
    for f in s1_data["facts"]:
        para_to_facts.setdefault(f["para_id"], []).append({
            "para_id": f["para_id"],
            "quote": f["quote"],
            "kind": f["kind"],
            "actor_role": f["actor_role"],
            "time_text": f["time_text"],
            "label": f["label"],
        })
    window_paras = [p for p in paragraphs_list if p["para_id"] in para_to_facts]
    idx = 0
    w_no = 0
    while idx < len(window_paras):
        w_no += 1
        chunk_p: List[Dict[str, Any]] = []
        tok_acc = 0
        while idx < len(window_paras):
            p = window_paras[idx]
            ptok = estimate_tokens(f"{p['header']} {p['text']}")
            if chunk_p and tok_acc + ptok > 1400:
                break
            chunk_p.append(p)
            tok_acc += ptok
            idx += 1
        excerpt_text = "\n\n".join(f"{p['header']} {p['text']}" for p in chunk_p)
        facts_out = [fact for p in chunk_p for fact in para_to_facts[p["para_id"]]]
        user_msg = f"[사건] {case_id}\n\n[보고서 발췌]\n{excerpt_text}\n\n[과제] 사실을 JSON으로 추출하세요."
        target = {"facts": facts_out}
        assistant_msg = json.dumps(target, ensure_ascii=False)
        tok = estimate_tokens(_TF_SYSTEM) + estimate_tokens(user_msg) + estimate_tokens(assistant_msg) + 60
        if tok <= MAX_SEQ_TOKENS:
            tf_rows.append({
                "example_id": f"TF-{case_id}-{w_no:02d}",
                "task": "T-F",
                "case_id": case_id,
                "split": split,
                "attribute": None,
                "principle": None,
                "grade": "B",
                "loss_weight": 1.0,
                "is_hard_negative": False,
                "is_rare_attribute": False,
                "qlora_sft_v1_eligible": True,
                "token_estimate": tok,
                "quote_within_600_chars": None,
                "messages": [
                    {"role": "system", "content": _TF_SYSTEM},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": assistant_msg},
                ],
                "target_json": target,
            })

    return tc_rows, tf_rows


def build_all_qlora(
    models_root: Path = MODELS_DIR,
    preprocessed_root: Path = DATA_PREPROCESSED_DIR,
    gold_root: Path = GOLD_DIR,
    index_root: Path = INDEX_DIR,
) -> Dict[str, Any]:
    """Generate T-A, T-P, T-C, T-F JSONL datasets for all completed Gemini cases."""
    if IS_HOLDOUT:
        raise SystemExit(f"Refusing to build QLoRA data from holdout registry {REGISTRY_NAME}: test cases must never be trained on.")
    registry = load_drive_sources()
    _holdout = [c["queue_id"] for c in registry["cases"] if is_holdout_case(c["queue_id"])]
    if _holdout:
        raise SystemExit(f"Refusing to build QLoRA data: holdout cases in registry: {_holdout}")
    splits = load_json(index_root / "splits.json")["case_to_split"]
    tax_data, _, attr_meta = load_taxonomy()

    consensus_path = gold_root / "consensus" / "three_ai_matrix.json"
    consensus_by_key: Dict[str, Dict[str, Any]] = {}
    if consensus_path.exists():
        c_doc = load_json(consensus_path)
        consensus_by_key = {r["review_key"]: r for r in c_doc.get("rows", [])}

    ta_all: List[Dict[str, Any]] = []
    tp_all: List[Dict[str, Any]] = []
    tc_all: List[Dict[str, Any]] = []
    tf_all: List[Dict[str, Any]] = []
    agg_stats = {"cases_included": [], "masked_insufficient": 0, "positives": 0, "negatives": 0, "s5b_hard_negatives": 0}

    for case in registry["cases"]:
        qid = case["queue_id"]
        cdir = models_root / "gemini" / "cases" / qid
        s3b_path = cdir / "s3b_attributes.verified.json"
        if not s3b_path.exists():
            continue
        paras_list = load_jsonl(preprocessed_root / qid / "paragraphs.jsonl")
        s1_data = load_json(cdir / "s1_facts.verified.json")
        s2_data = load_json(cdir / "s2_causes.json")
        s3b_data = load_json(s3b_path)
        s5a_data = load_json(cdir / "s5a_verify.json")
        s5a_passed = bool(s5a_data.get("s5a_deterministic", {}).get("passed"))
        s5b_path = cdir / "s5b_audit.json"
        s5b_by_attr = {it["attribute"]: it for it in load_json(s5b_path).get("items", [])} if s5b_path.exists() else {}

        split = splits[qid]
        ta_rows, st = build_ta_examples(qid, split, paras_list, s3b_data, s5a_passed, consensus_by_key, s5b_by_attr, attr_meta)
        tp_rows = build_tp_examples(qid, split, paras_list, s3b_data, tax_data)
        tc_rows, tf_rows = build_tc_and_tf_examples(qid, split, paras_list, s1_data, s2_data)

        ta_all.extend(ta_rows)
        tp_all.extend(tp_rows)
        tc_all.extend(tc_rows)
        tf_all.extend(tf_rows)
        agg_stats["cases_included"].append(qid)
        agg_stats["masked_insufficient"] += st["masked_insufficient"]
        agg_stats["positives"] += st["positives"]
        agg_stats["negatives"] += st["negatives"]
        agg_stats["s5b_hard_negatives"] += st["s5b_hard_negatives"]

    qlora_dir = gold_root / "qlora"
    dump_jsonl(qlora_dir / "gemini_t_a.jsonl", ta_all)
    dump_jsonl(qlora_dir / "gemini_t_p.jsonl", tp_all)
    dump_jsonl(qlora_dir / "gemini_t_c.jsonl", tc_all)
    dump_jsonl(qlora_dir / "gemini_t_f.jsonl", tf_all)

    stats_doc = {
        "schema_version": "1.0",
        "approved": False,
        "can_ship": False,
        "max_seq_tokens": MAX_SEQ_TOKENS,
        "cases_included": agg_stats["cases_included"],
        "counts": {
            "T-A": len(ta_all),
            "T-P": len(tp_all),
            "T-C": len(tc_all),
            "T-F": len(tf_all),
        },
        "t_a_breakdown": {
            "positives": agg_stats["positives"],
            "negatives": agg_stats["negatives"],
            "masked_insufficient": agg_stats["masked_insufficient"],
            "s5b_hard_negatives": agg_stats["s5b_hard_negatives"],
            "split_distribution": dict(Counter(r["split"] for r in ta_all)),
            "grade_distribution": dict(Counter(r["grade"] for r in ta_all)),
        },
        "note": "Discussion questions, virtual scenarios, and action plans are intentionally excluded from QLoRA training.",
    }
    dump_json(qlora_dir / "dataset_stats.json", stats_doc)
    return stats_doc


def main() -> int:
    parser = argparse.ArgumentParser(description="Build QLoRA gold JSONL datasets.")
    parser.parse_args()
    stats = build_all_qlora()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
