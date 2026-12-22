"""Deterministic Markdown report renderer (S4a + S4b -> report.md & report.trace.md)."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    DATA_PREPROCESSED_DIR,
    MODELS_DIR,
    load_json,
    load_paragraphs,
    load_taxonomy,
    normalize_for_match,
    validate_file_against_schema,
    load_effective_s5b,
)

_DECISION_KO = {
    "weak": "취약(미진)",
    "not_weak": "비취약",
    "insufficient": "근거 부족",
}

_CAUSE_TYPE_KO = {
    "direct": "직접원인",
    "root": "근본원인",
    "contributing": "기여원인",
}


def validate_s4_inputs(
    case_id: str,
    model_dir: Path,
    preprocessed_root: Optional[Path] = None,
) -> Tuple[List[str], Dict[str, Any]]:
    """Validate S4a + S4b JSON payloads strictly against verified S1/S2/S3b/S0."""
    paras = load_paragraphs(case_id, preprocessed_root)
    s1 = load_json(model_dir / "s1_facts.verified.json")
    s2 = load_json(model_dir / "s2_causes.json")
    s3b = load_json(model_dir / "s3b_attributes.verified.json")
    s4a = load_json(model_dir / "s4a_report_facts.json")
    s4b = load_json(model_dir / "s4b_report_education.json")
    _, ordered_codes, _ = load_taxonomy()

    errors = (
        validate_file_against_schema(s4a, "s4a_report_facts.schema.json")
        + validate_file_against_schema(s4b, "s4b_report_education.schema.json")
    )

    valid_facts = {f["fact_id"] for f in s1["facts"]}
    valid_causes = {c["id"] for c in s2["causes"]}
    s3b_by_code = {a["attribute"]: a for a in s3b["attributes"]}
    weak_codes = {a["attribute"] for a in s3b["attributes"] if a["decision"] == "weak"}
    valid_refs = valid_facts | valid_causes | {f"A:{c}" for c in ordered_codes}

    def check_refs(refs: List[str], ctx: str) -> None:
        for r in refs:
            if r not in valid_refs:
                errors.append(f"{ctx}: unknown ref '{r}'")

    sec1 = s4a["sections"]["s1_overview"]
    for item in sec1:
        check_refs(item["refs"], f"s1_overview.{item['field']}")

    sec2 = s4a["sections"]["s2_causes"]
    for item in sec2:
        check_refs(item["refs"], f"s2_causes.{item['cause_id']}")

    sec3 = s4a["sections"]["s3_safety_culture"]
    rendered_weak_codes = []
    for w in sec3["weak_attributes"]:
        code = w["attribute"]
        rendered_weak_codes.append(code)
        if code not in weak_codes:
            errors.append(f"s3.weak_attributes: '{code}' is not weak in s3b_attributes.verified.json")
        check_refs(w["refs"], f"s3.weak.{code}")
        for q in w["quotes"]:
            pid = q["para_id"]
            if pid not in paras or normalize_for_match(q["quote"]) not in normalize_for_match(paras[pid]["text"]):
                errors.append(f"s3.weak.{code}: quote mismatch at {pid}")

    if set(rendered_weak_codes) != weak_codes:
        errors.append(
            f"s3.weak_attributes mismatch with S3b weak set: "
            f"rendered={sorted(rendered_weak_codes)} expected={sorted(weak_codes)}"
        )

    for ins in sec3["insufficient_attributes"]:
        check_refs(ins["refs"], f"s3.insufficient.{ins['attribute']}")
        if s3b_by_code.get(ins["attribute"], {}).get("decision") != "insufficient":
            errors.append(f"s3.insufficient: '{ins['attribute']}' is not insufficient in S3b")

    summary_codes = [row["attribute"] for row in sec3["all_40_summary"]]
    if summary_codes != ordered_codes:
        errors.append("s3.all_40_summary must contain all 40 codes in exact order")
    else:
        for row in sec3["all_40_summary"]:
            expected_dec = s3b_by_code[row["attribute"]]["decision"]
            if row["decision"] != expected_dec:
                errors.append(f"s3.all_40_summary.{row['attribute']}: decision {row['decision']} != {expected_dec}")

    # Validate S4b educational sections
    case_meta = s2["case_meta"]
    plant_unit = case_meta.get("plant_unit", "")
    occurred_date = case_meta.get("occurred_at", "")[:10]
    s4_disc = s4b["sections"]["s4_discussion"]
    for fq in s4_disc["field_questions"]:
        check_refs(fq["target_refs"], f"s4.field_question.{fq['q_no']}")
    for sc in s4_disc["team_scenarios"]:
        check_refs(sc["target_refs"], f"s4.team_scenario.{sc['s_no']}")
        if not sc["is_virtual_scenario"]:
            errors.append(f"s4.team_scenario.{sc['s_no']}: is_virtual_scenario must be true")
        if plant_unit and plant_unit != "보고서에 없음" and plant_unit in sc["scenario_text"]:
            errors.append(f"s4.team_scenario.{sc['s_no']}: must not name actual plant_unit '{plant_unit}'")
        if occurred_date and re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", occurred_date) and occurred_date in sc["scenario_text"]:
            errors.append(f"s4.team_scenario.{sc['s_no']}: must not include actual event date '{occurred_date}'")

    for grp in ("individual", "team_dept"):
        for idx, act in enumerate(s4b["sections"]["s5_actions"][grp], 1):
            check_refs(act["target_refs"], f"s5.{grp}.{idx}")

    for tn in s4b["sections"]["s6_tech_notes"]:
        check_refs(tn["refs"], f"s6.{tn['tech_note_id']}")

    bundle = {
        "s1": s1,
        "s2": s2,
        "s3b": s3b,
        "s4a": s4a,
        "s4b": s4b,
        "paras": paras,
    }
    return errors, bundle


def render_reports(
    case_id: str,
    model_dir: Path,
    preprocessed_root: Optional[Path] = None,
    *,
    draft_before_s5b: bool = False,
    audit_completed: bool = False,
) -> Tuple[bool, Dict[str, Any]]:
    """Render report.md and report.trace.md from validated S4a/S4b JSON."""
    errors, bundle = validate_s4_inputs(case_id, model_dir, preprocessed_root)
    if errors:
        return False, {"case_id": case_id, "errors": errors}
    if audit_completed:
        audit_path = model_dir / "s5b_audit.json"
        if draft_before_s5b or not audit_path.exists():
            return False, {"case_id": case_id, "errors": ["Audited mode requires an audit and cannot be a pre-audit draft."]}
        audit = load_json(audit_path)
        schema = load_json(Path(__file__).resolve().parents[1] / "schemas/s5_verify.schema.json")["properties"]["s5b_blind_audit"]
        from common import validate_against_schema
        errors = validate_against_schema({k: audit.get(k) for k in ("auditor_mode", "items")}, schema)
        if errors:
            return False, {"case_id": case_id, "errors": errors}
        load_effective_s5b(model_dir)

    s2 = bundle["s2"]
    s4a = bundle["s4a"]
    s4b = bundle["s4b"]
    _, _, attr_meta = load_taxonomy()

    meta = s2["case_meta"]
    overview_by_field = {row["field"]: row for row in s4a["sections"]["s1_overview"]}

    md_lines: List[str] = []
    trace_lines: List[str] = []

    def emit(line: str = "", trace_suffix: Optional[str] = None) -> None:
        md_lines.append(line)
        if trace_suffix and line:
            trace_lines.append(f"{line} `{trace_suffix}`")
        else:
            trace_lines.append(line)

    emit(f"# {meta['title']} ({case_id} 안전문화 교육용 원인분석 보고서)")
    emit("")
    emit("> [!NOTE]")
    emit("> 본 문서는 공개 OPIS 사건조사보고서를 바탕으로 작성된 AI 안전문화 교육용 분석 초안(`approved=false`, `can_ship=false`)이며, KINS 공식 조사결과·한수원 공식 평가·현장 작업절차서가 아닙니다.")
    if draft_before_s5b:
        emit("> **S5b 감사 전 초안** — 독립 모델의 블라인드 감사와 전문가 승인은 미완료입니다. 아래 취약·비취약·근거 부족은 ChatGPT 트랙의 잠정 판정이며, 3모델 합의나 승인된 최종 판정이 아닙니다.")
        emit("> 사용 범위: 1~3절은 검증된 분석 JSON의 서술이고, 4~5절은 교육용 창작입니다. 6절은 해당 분석의 기술 참고사항입니다. 교육 과제는 실제 설비의 조작 지시나 승인된 작업계획을 대신하지 않습니다.")
    if audit_completed:
        emit("> **S5b 감사 완료·전문가 승인 전 초안** — 독립 블라인드 감사 결과를 반영했습니다. 전문가 승인과 배포는 미완료이며 `approved=false`, `can_ship=false`입니다. 속성 판정은 이 트랙의 분석이며 3모델 통합 결과는 별도 통합표에서 확인합니다.")
        emit("> 1~3절은 검증된 분석, 4~5절은 교육용 창작, 6절은 기술 참고사항입니다. 교육 과제는 현장 작업절차서를 대신하지 않습니다.")
    emit("")

    emit("## 1. 사건 개요")
    field_labels = [
        ("title", "사건명"),
        ("occurred_at", "발생일시"),
        ("plant_unit", "발전소명"),
        ("category", "사건분류"),
        ("summary", "사건요약"),
        ("operating_state", "운전상태"),
    ]
    for fkey, flabel in field_labels:
        row = overview_by_field.get(fkey)
        val = row["text"] if row else meta.get(fkey, "보고서에 없음")
        refs = ",".join(row["refs"]) if row else ",".join(meta.get("meta_fact_ids", []))
        emit(f"- **{flabel}**: {val}", f"[근거: {refs}]")
    emit("")

    emit("### 주요 사건 경과 및 방벽 분석")
    for tl in s2["timeline"]:
        emit(f"- **({tl['seq']}) {tl['time_text']}**: {tl['description']}", f"[근거: {','.join(tl['fact_ids'])}]")
    if s2["barriers"]:
        emit("")
        emit("| 방벽 ID | 방벽명 | 유형 | 상태 | 설명 |")
        emit("|---|---|---|---|---|")
        for b in s2["barriers"]:
            emit(
                f"| {b['id']} | {b['name']} | {b['barrier_type']} | `{b['status']}` | {b['description']} |",
                f"[근거: {','.join(b['fact_ids'])}]",
            )
    emit("")

    emit("## 2. 원인 분석")
    causes_by_id = {c["id"]: c for c in s2["causes"]}
    s4a_causes = s4a["sections"]["s2_causes"]
    for ctype in ("direct", "root", "contributing"):
        emit(f"### {_CAUSE_TYPE_KO[ctype]}")
        matched = [c for c in s4a_causes if c["cause_type"] == ctype]
        if not matched:
            emit("- 보고서에서 직접 확인된 해당 유형 원인이 명시되지 않았습니다.")
            continue
        for c_item in matched:
            cid = c_item["cause_id"]
            c_struct = causes_by_id[cid]
            origin_tag = "보고서 명시 원인" if c_item["origin"] == "report_stated" else "분석 의견(추론)"
            emit(f"- **[{cid}] ({origin_tag})** {c_item['text']}", f"[근거: {','.join(c_item['refs'])}]")
            for step in c_struct.get("why_chain", []):
                emit(
                    f"  - Why {step['step']}: {step['why']}",
                    f"[근거: {','.join(step['fact_ids'])}]",
                )
        emit("")

    if s2.get("not_determined"):
        emit("### 사실 부족으로 미확정된 쟁점")
        for nd in s2["not_determined"]:
            emit(f"- **{nd['issue']}**: {nd['reason']}", f"[근거: {','.join(nd['fact_ids']) or '없음'}]")
        emit("")

    emit("## 3. 원자력안전문화 관점 분석")
    sec3 = s4a["sections"]["s3_safety_culture"]
    if not sec3["weak_attributes"]:
        emit("- 본 보고서에서 R1~R10 판정 기준을 모두 충족하는 취약(미진) 속성이 확정되지 않았습니다.")
    else:
        for w in sec3["weak_attributes"]:
            code = w["attribute"]
            am = attr_meta[code]
            emit(f"### {code}. {am['name']} ({am['principle']} 원칙)")
            emit(f"- **원칙 정의**: {am['principle_definition']}")
            emit(f"- **속성 정의**: {am['definition']}")
            emit(f"- **연결된 원인**: {', '.join(w['cause_ids'])}", f"[근거: {','.join(w['refs'])}]")
            emit("- **보고서 원문 근거**:")
            for q in w["quotes"]:
                pr_str = f"인쇄 {q['print_page']}쪽" if q["print_page"] is not None else "인쇄 없음"
                for quote_line in q["quote"].split("\n"):
                    emit(f"  > {quote_line}")
                emit(f"  - 위치: `[{q['para_id']}]` (§{q['section']}, {pr_str}, PDF {q['pdf_page']}쪽)")
            emit(f"- **안전문화 관점 분석**: {w['analysis_text']}", f"[근거: {','.join(w['refs'])}]")
            emit("")

    if sec3["insufficient_attributes"]:
        emit("### 추가 확인이 필요한 속성 (근거 부족)")
        for ins in sec3["insufficient_attributes"]:
            code = ins["attribute"]
            am = attr_meta[code]
            emit(f"- **{code} ({am['name']})**: {ins['reason']}", f"[참고: {','.join(ins['refs']) or '없음'}]")
        emit("")

    emit("### 부록: KHNP 안전문화 40속성 전수 판정 요약")
    emit("| 원칙 | 코드 | 속성명 | 판정 | 판정 사유 |")
    emit("|---|---|---|---|---|")
    for row in sec3["all_40_summary"]:
        code = row["attribute"]
        am = attr_meta[code]
        dec_ko = _DECISION_KO[row["decision"]]
        safe_reason = row["reason"].replace("|", "/")
        emit(f"| {am['principle']} | {code} | {am['name']} | {dec_ko} | {safe_reason} |", f"[근거: A:{code}]")
    emit("")

    emit("## 4. 교육용 토론 질문")
    emit("### 현장 적용 질문 (3개)")
    s4_disc = s4b["sections"]["s4_discussion"]
    for fq in s4_disc["field_questions"]:
        refs_str = ", ".join(fq["target_refs"])
        emit(f"{fq['q_no']}. **{fq['question']}** (겨냥 대상: {refs_str})", "[교육용 창작]")
        emit(f"   - 진행 가이드: {fq['guidance']}", "[교육용 창작]")
    emit("")

    emit("### 팀 토론용 시나리오 (2개)")
    for sc in s4_disc["team_scenarios"]:
        refs_str = ", ".join(sc["target_refs"])
        emit(f"#### 시나리오 {sc['s_no']}. [가상 시나리오] {sc['title']} (겨냥 대상: {refs_str})", "[교육용 창작]")
        emit(sc["scenario_text"], "[교육용 창작]")
        for dp in sc["discussion_prompts"]:
            emit(f"- 토의 포인트: {dp}", "[교육용 창작]")
        emit("")

    emit("## 5. 실천 과제")
    s5_act = s4b["sections"]["s5_actions"]
    emit("### 개인 차원의 실천 사항")
    emit("| 연번 | 누가 | 언제까지(주기) | 무엇을 | 확인 방법 | 겨냥 대상 |")
    emit("|---:|---|---|---|---|---|")
    for idx, act in enumerate(s5_act["individual"], 1):
        emit(
            f"| {idx} | {act['who']} | {act['cadence_or_deadline']} | {act['what']} | {act['verification']} | {', '.join(act['target_refs'])} |",
            "[교육용 창작]",
        )
    emit("")

    emit("### 팀/부서 차원의 개선 과제")
    emit("| 연번 | 누가 | 언제까지(주기) | 무엇을 | 확인 방법 | 겨냥 대상 |")
    emit("|---:|---|---|---|---|---|")
    for idx, act in enumerate(s5_act["team_dept"], 1):
        emit(
            f"| {idx} | {act['who']} | {act['cadence_or_deadline']} | {act['what']} | {act['verification']} | {', '.join(act['target_refs'])} |",
            "[교육용 창작]",
        )
    emit("")

    emit("## 6. 참고사항: 사건의 기술적 세부내용")
    for tn in s4b["sections"]["s6_tech_notes"]:
        emit(f"- **[{tn['tech_note_id']}]** {tn['text']}", f"[근거: {','.join(tn['refs']) or '없음'}]")
    emit("")

    report_text = "\n".join(md_lines)
    if draft_before_s5b or audit_completed:
        trace_lines.extend([
            "## 추적 색인",
            "",
            ("S5b 감사 완료·전문가 승인 전 초안." if audit_completed else "S5b 감사 전 초안.") + " `approved=false`, `can_ship=false`. 사실 ID는 s1_facts.verified.json, 원인 ID는 s2_causes.json, A:속성코드는 s3b_attributes.verified.json에 연결됩니다. 아래 인용은 S1 검증본 그대로이며 문단·쪽수는 S0 머리글 값입니다.",
            "",
        ])
        # Include only cited facts, not unrelated or unselected source paragraphs.
        cited_facts = set(re.findall(r"F-ROOT-[0-9]{3}-[0-9]+", "\n".join(trace_lines)))
        for fact in bundle["s1"]["facts"]:
            if fact["fact_id"] not in cited_facts:
                continue
            trace_lines.append(f"### {fact['fact_id']}")
            trace_lines.append(f"- 문단: `{fact['para_id']}` / §{fact['section']} / 인쇄쪽: {fact['print_page']} / PDF쪽: {fact['pdf_page']}")
            trace_lines.extend(f"> {line}" for line in fact["quote"].split("\n"))
            trace_lines.append("")
    trace_text = "\n".join(trace_lines)
    (model_dir / "report.md").write_text(report_text, encoding="utf-8")
    (model_dir / "report.trace.md").write_text(trace_text, encoding="utf-8")

    char_count = len(report_text)
    non_ws_chars = len(re.sub(r"\s+", "", report_text))
    return True, {
        "case_id": case_id,
        "report_path": str(model_dir / "report.md"),
        "trace_path": str(model_dir / "report.trace.md"),
        "char_count": char_count,
        "non_whitespace_chars": non_ws_chars,
        "meets_6000_char_target": non_ws_chars >= 6000,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render report.md and report.trace.md from validated S4 JSON.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--model", default="gemini", choices=["gemini", "claude", "chatgpt"])
    parser.add_argument("--preprocessed-root", type=Path, default=DATA_PREPROCESSED_DIR)
    parser.add_argument("--draft-before-s5b", action="store_true", help="Mark both reports as drafts awaiting independent S5b audit.")
    parser.add_argument("--audit-completed", action="store_true", help="Render audited drafts, keeping expert approval false.")
    args = parser.parse_args()

    model_dir = MODELS_DIR / args.model / "cases" / args.case
    ok, res = render_reports(args.case, model_dir, args.preprocessed_root, draft_before_s5b=args.draft_before_s5b, audit_completed=args.audit_completed)
    import json

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
