"""Pure-stdlib OOXML (.xlsx) workbook and UTF-8 BOM CSV generator for human & 3-AI review."""
from __future__ import annotations

import argparse
import csv
import datetime
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from common import (
    EXPORTS_DIR,
    GOLD_DIR,
    INDEX_DIR,
    IS_HOLDOUT,
    SET_EXPORTS_DIR,
    SET_GOLD_DIR,
    SET_INDEX_DIR,
    SET_NAME,
    MODELS_DIR,
    RARE_ATTRIBUTES,
    load_drive_sources,
    load_json,
    load_effective_s5b,
    load_taxonomy,
    sanitize_formula_cell,
)

# Style indices in styles.xml
STYLE_DEFAULT = 0
STYLE_TITLE = 1
STYLE_HEADER = 2
STYLE_WRAP = 3
STYLE_WEAK = 4
STYLE_NOT_WEAK = 5
STYLE_INSUFF = 6
STYLE_PENDING = 7
STYLE_CENTER = 8
STYLE_YELLOW = 9
STYLE_YELLOW_CENTER = 10
STYLE_YELLOW_WRAP = 11
STYLE_YELLOW_BOLD = 12


def _col_letter(col_idx_1based: int) -> str:
    """Convert 1-based column index to Excel column letters (1 -> A, 27 -> AA)."""
    out = []
    n = col_idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _xml_cell(
    ref: str,
    val: Any,
    style: int = STYLE_DEFAULT,
    is_formula: bool = False,
) -> str:
    """Serialize one OOXML <c> element safely."""
    if is_formula:
        formula_str = escape(str(val).lstrip("="))
        return f'<c r="{ref}" s="{style}"><f>{formula_str}</f></c>'
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return f'<c r="{ref}" s="{style}"><v>{val}</v></c>'
    safe_txt = sanitize_formula_cell(val)
    return f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{escape(safe_txt)}</t></is></c>'


def _build_sheet_xml(
    rows: List[List[Tuple[Any, int, bool]]],
    col_widths: List[int],
    freeze_row: int = 1,
) -> str:
    """Build OOXML worksheet XML with column widths, optional freeze pane, and typed cells."""
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths, 1)
    )
    sheet_views = ""
    if freeze_row > 0:
        sheet_views = (
            '<sheetViews><sheetView workbookViewId="0">'
            f'<pane ySplit="{freeze_row}" topLeftCell="A{freeze_row + 1}" activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews>'
        )

    row_xml_parts: List[str] = []
    for r_idx, row_cells in enumerate(rows, 1):
        cells_xml = "".join(
            _xml_cell(f"{_col_letter(c_idx)}{r_idx}", val, style=st, is_formula=is_f)
            for c_idx, (val, st, is_f) in enumerate(row_cells, 1)
        )
        row_xml_parts.append(f'<row r="{r_idx}">{cells_xml}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{sheet_views}"
        f"<cols>{cols_xml}</cols>"
        f"<sheetData>{''.join(row_xml_parts)}</sheetData>"
        "</worksheet>"
    )


def _styles_xml() -> str:
    """Generate clean styles.xml with 13 cell formats including yellow expert-review shading."""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="4">'
        '<font><sz val="10"/><name val="Malgun Gothic"/></font>'
        '<font><b/><sz val="13"/><color rgb="FF1F3864"/><name val="Malgun Gothic"/></font>'
        '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Malgun Gothic"/></font>'
        '<font><b/><sz val="10"/><color rgb="FF1F1F1F"/><name val="Malgun Gothic"/></font>'
        '</fonts>'
        '<fills count="8">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1F3864"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFCE4D6"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE2EFDA"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFFF2CC"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFEDEDED"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFFF59D"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FFD9D9D9"/></left>'
        '<right style="thin"><color rgb="FFD9D9D9"/></right>'
        '<top style="thin"><color rgb="FFD9D9D9"/></top>'
        '<bottom style="thin"><color rgb="FFD9D9D9"/></bottom>'
        '<diagonal/>'
        '</border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="13">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyBorder="1"><alignment vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0"><alignment vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="2" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyBorder="1"><alignment vertical="top" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="3" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="4" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="5" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="6" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="7" borderId="1" applyFill="1" applyBorder="1"><alignment vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="7" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="7" borderId="1" applyFill="1" applyBorder="1"><alignment vertical="top" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="7" borderId="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="top"/></xf>'
        '</cellXfs>'
        '</styleSheet>'
    )


def write_xlsx(sheets: List[Tuple[str, List[List[Tuple[Any, int, bool]]], List[int], int]], out_path: Path) -> None:
    """Write a complete valid OOXML .xlsx file from structured sheet rows."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        + "".join(
            f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _, _, _) in enumerate(sheets, 1)
        )
        + '</sheets><calcPr calcId="191029" calcMode="autoNoTable" fullCalcOnLoad="1" forceFullCalc="1" iterate="1" iterateCount="100" iterateDelta="0.001"/></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + "</Relationships>"
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", _styles_xml())
        for idx, (_name, rows, widths, freeze) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _build_sheet_xml(rows, widths, freeze))


def _decision_style(dec: Optional[str]) -> int:
    if dec == "weak":
        return STYLE_WEAK
    if dec == "not_weak":
        return STYLE_NOT_WEAK
    if dec == "insufficient":
        return STYLE_INSUFF
    return STYLE_PENDING


def build_master_excel(
    models_root: Path = MODELS_DIR,
    gold_root: Path = SET_GOLD_DIR,
    index_root: Path = SET_INDEX_DIR,
    exports_root: Path = SET_EXPORTS_DIR,
) -> Path:
    """Generate the 5-sheet human review workbook + UTF-8 BOM CSV mirror."""
    registry = load_drive_sources()
    _n_cases = len(registry["cases"])
    _last = _n_cases * 40 + 1
    splits = load_json(index_root / "splits.json")["case_to_split"] if (index_root / "splits.json").exists() else {}
    manifest = load_json(index_root / "manifest.json") if (index_root / "manifest.json").exists() else {"cases": []}
    manifest_by_qid = {c["queue_id"]: c for c in manifest.get("cases", [])}
    matrix = load_json(gold_root / "consensus" / "three_ai_matrix.json")
    expert_q = load_json(gold_root / "consensus" / "expert_queue.json")
    _, ordered_codes, attr_meta = load_taxonomy()

    # Load per-model attribute dictionaries
    model_case_data: Dict[str, Dict[str, Dict[str, Any]]] = {"gemini": {}, "claude": {}, "chatgpt": {}}
    model_s5a: Dict[str, Dict[str, Any]] = {"gemini": {}, "claude": {}, "chatgpt": {}}
    model_s5b: Dict[str, Dict[str, Dict[str, Any]]] = {"gemini": {}, "claude": {}, "chatgpt": {}}
    for c in registry["cases"]:
        qid = c["queue_id"]
        for m in ("gemini", "claude", "chatgpt"):
            cdir = models_root / m / "cases" / qid
            s3b_p = cdir / "s3b_attributes.verified.json"
            if s3b_p.exists():
                s3b_doc = load_json(s3b_p)
                model_case_data[m][qid] = {a["attribute"]: a for a in s3b_doc["attributes"]}
                s5a_p = cdir / "s5a_verify.json"
                if s5a_p.exists():
                    model_s5a[m][qid] = load_json(s5a_p).get("s5a_deterministic", {})
                s5b_p = cdir / "s5b_audit.json"
                if s5b_p.exists():
                    model_s5b[m][qid] = load_effective_s5b(cdir)

    expert_keys = {it["review_key"] for it in expert_q.get("items", [])}
    expert_flags_by_key = {it["review_key"]: ", ".join(it.get("s5b_flags", [])) for it in expert_q.get("items", [])}

    # Sheet 3: 3AI_40속성_통합판정 (build first so row count = 1,520 is known for Sheet 1 formulas)
    s3_headers = [
        "검토키", "관리번호", "사건ID", "원칙", "속성코드", "속성명", "희귀속성",
        "Gemini_판정", "Gemini_근거유형", "Gemini_근거수준", "Gemini_사유", "Gemini_인용위치", "Gemini_S5a",
        "Claude_판정", "Claude_사유", "Claude_인용위치",
        "ChatGPT_판정", "ChatGPT_사유", "ChatGPT_인용위치",
        "완료모델수", "선정표수(weak)", "근거부족수", "1차_통합분류",
        "전문가_판정", "전문가_사유", "검토자", "검토일", "최종_QLoRA등급",
        "전문가검토필요", "S5b_미해결감사플래그", "Claude_S5a", "ChatGPT_S5a",
    ]
    s3_rows: List[List[Tuple[Any, int, bool]]] = [
        [(h, STYLE_HEADER, False) for h in s3_headers]
    ]
    csv_rows: List[List[str]] = [s3_headers]

    for idx, row in enumerate(matrix["rows"], 2):
        qid = row["case_id"]
        code = row["attribute"]
        rkey = row["review_key"]
        is_expert = bool(row.get("expert_required") or rkey in expert_keys)
        s5b_flag_str = expert_flags_by_key.get(rkey, "")
        g_row = model_case_data["gemini"].get(qid, {}).get(code)
        c_row = model_case_data["claude"].get(qid, {}).get(code)
        o_row = model_case_data["chatgpt"].get(qid, {}).get(code)

        def _loc_str(r: Optional[Dict[str, Any]]) -> str:
            if not r or not r.get("evidence"):
                return ""
            return "; ".join(f"{e['para_id']} (§{e['section']}, p.{e['print_page']})" for e in r["evidence"])

        g_dec = g_row["decision"] if g_row else ""
        g_basis = g_row["basis"] if g_row else ""
        g_evlvl = g_row["evidence_level"] if g_row else ""
        g_reason = g_row["reason"] if g_row else ""
        g_loc = _loc_str(g_row)
        g_s5a = "PASS" if model_s5a["gemini"].get(qid, {}).get("passed") else ("" if not g_row else "FAIL")

        c_dec = c_row["decision"] if c_row else ""
        c_reason = c_row["reason"] if c_row else ""
        c_loc = _loc_str(c_row)

        o_dec = o_row["decision"] if o_row else ""
        o_reason = o_row["reason"] if o_row else ""
        o_loc = _loc_str(o_row)

        # Live Excel formulas across H(Gemini), N(Claude), Q(ChatGPT)
        f_completed = f'=COUNTIF(H{idx},"<>")+COUNTIF(N{idx},"<>")+COUNTIF(Q{idx},"<>")'
        f_weak = f'=COUNTIF(H{idx},"weak")+COUNTIF(N{idx},"weak")+COUNTIF(Q{idx},"weak")'
        f_insuff = f'=COUNTIF(H{idx},"insufficient")+COUNTIF(N{idx},"insufficient")+COUNTIF(Q{idx},"insufficient")'
        blocked = f'OR(M{idx}="FAIL",AE{idx}="FAIL",AF{idx}="FAIL",AD{idx}<>"")'
        f_class = (
            f'=IF({blocked},"검증·감사보류(마스크)",IF(T{idx}<3,"대기(다중AI 미완)",'
            f'IF(U{idx}>=2,"취약 확정",IF(AND(U{idx}=0,V{idx}<=1),"비취약 확정",'
            f'IF(U{idx}=1,"전문가 검토","근거부족(마스크)")))))'
        )
        f_grade = (
            f'=IF(X{idx}<>"",IF(OR(X{idx}="weak",X{idx}="not_weak"),"A","X"),'
            f'IF({blocked},"X",IF(T{idx}<3,IF(T{idx}=0,"X","C"),'
            f'IF(OR(U{idx}>=2,AND(U{idx}=0,V{idx}<=1)),"B",IF(AND(U{idx}=1,V{idx}=0),"C","X")))))'
        )
        c_s5a = "PASS" if model_s5a["claude"].get(qid, {}).get("passed") else ("FAIL" if c_row else "")
        o_s5a = "PASS" if model_s5a["chatgpt"].get(qid, {}).get("passed") else ("FAIL" if o_row else "")

        st_def = STYLE_YELLOW if is_expert else STYLE_DEFAULT
        st_ctr = STYLE_YELLOW_CENTER if is_expert else STYLE_CENTER
        st_wrp = STYLE_YELLOW_WRAP if is_expert else STYLE_WRAP
        st_need = STYLE_YELLOW_BOLD if is_expert else STYLE_CENTER

        excel_row: List[Tuple[Any, int, bool]] = [
            (rkey, st_ctr, False),
            (qid, st_ctr, False),
            (row["event_id"], st_ctr, False),
            (row["principle"], st_ctr, False),
            (code, st_ctr, False),
            (row["attribute_name"], st_def, False),
            ("Y" if row["is_rare_attribute"] else "N", st_ctr, False),
            (g_dec, _decision_style(g_dec or None), False),
            (g_basis, st_ctr, False),
            (g_evlvl, st_ctr, False),
            (g_reason, st_wrp, False),
            (g_loc, st_wrp, False),
            (g_s5a, st_ctr, False),
            (c_dec, _decision_style(c_dec or None), False),
            (c_reason, st_wrp, False),
            (c_loc, st_wrp, False),
            (o_dec, _decision_style(o_dec or None), False),
            (o_reason, st_wrp, False),
            (o_loc, st_wrp, False),
            (f_completed, st_ctr, True),
            (f_weak, st_ctr, True),
            (f_insuff, st_ctr, True),
            (f_class, st_ctr, True),
            ("", STYLE_YELLOW_BOLD if is_expert else STYLE_PENDING, False),
            ("", st_wrp, False),
            ("", st_ctr, False),
            ("", st_ctr, False),
            (f_grade, st_ctr, True),
            ("Y" if is_expert else "N", st_need, False),
            (s5b_flag_str, st_wrp, False),
            (c_s5a, st_ctr, False),
            (o_s5a, st_ctr, False),
        ]
        s3_rows.append(excel_row)
        csv_rows.append([
            rkey, qid, row["event_id"], row["principle"], code, row["attribute_name"],
            "Y" if row["is_rare_attribute"] else "N",
            g_dec, g_basis, g_evlvl, g_reason, g_loc, g_s5a,
            c_dec, c_reason, c_loc,
            o_dec, o_reason, o_loc,
            str(row["completed_models"]), str(row["weak_votes"]),
            str(sum(1 for v in row["votes"].values() if v == "insufficient")),
            row["final_status"], "", "", "", "", row["grade"],
            "Y" if is_expert else "N", s5b_flag_str, c_s5a, o_s5a,
        ])

    s3_widths = [18, 11, 13, 8, 10, 18, 9, 13, 13, 12, 46, 32, 11, 13, 38, 28, 13, 38, 28, 11, 13, 11, 18, 13, 30, 12, 12, 13, 14, 28, 13, 16]

    # Sheet 1: 요약_대시보드
    now_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    s1_rows: List[List[Tuple[Any, int, bool]]] = [
        [("OPIS Gold Benchmarks — 3-AI 안전문화 통합 대시보드", STYLE_TITLE, False)],
        [(f"생성 시각: {now_str} | 승인 상태: approved=false / can_ship=false (전문가 확정 전)", STYLE_DEFAULT, False)],
        [("항목", STYLE_HEADER, False), ("값 / 수식", STYLE_HEADER, False), ("설명", STYLE_HEADER, False)],
        [("총 대상 사건 수", STYLE_DEFAULT, False), (_n_cases, STYLE_CENTER, False), (f"holdout 세트 {SET_NAME} {_n_cases}건 (학습 사용 금지)" if IS_HOLDOUT else "Google Drive 중복본(19dpYCGMAgVJ4fblVnIHewHCF9FSdHDTj) 제외 38건", STYLE_DEFAULT, False)],
        [(f"총 평가 행 수 ({_n_cases}×40)", STYLE_DEFAULT, False), ('=COUNTA(\'3AI_40속성_통합판정\'!A2:A' + str(_last) + ')', STYLE_CENTER, True), (f"사건 {_n_cases}건 × KHNP 40속성", STYLE_DEFAULT, False)],
        [("Gemini 완료 행 수", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!H2:H' + str(_last) + ',"<>")', STYLE_CENTER, True), ("독립 분석 적재 행 수", STYLE_DEFAULT, False)],
        [("Gemini 취약(weak) 행 수", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!H2:H' + str(_last) + ',"weak")', STYLE_CENTER, True), ("Gemini 트랙 취약 판정(감사 이견 포함)", STYLE_DEFAULT, False)],
        [("Claude 완료 행 수", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!N2:N' + str(_last) + ',"<>")', STYLE_CENTER, True), ("독립 분석 적재 행 수", STYLE_DEFAULT, False)],
        [("ChatGPT 완료 행 수", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!Q2:Q' + str(_last) + ',"<>")', STYLE_CENTER, True), ("독립 분석 적재 행 수", STYLE_DEFAULT, False)],
        [("1차 취약 확정 (≥2표)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!W2:W' + str(_last) + ',"취약 확정")', STYLE_CENTER, True), ("3개 AI 중 2표 이상 weak", STYLE_DEFAULT, False)],
        [("1차 비취약 확정 (0표)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!W2:W' + str(_last) + ',"비취약 확정")', STYLE_CENTER, True), ("취약 0표·명시적 비취약 2표 이상", STYLE_DEFAULT, False)],
        [("전문가 직접 검토 (1표)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!W2:W' + str(_last) + ',"전문가 검토")', STYLE_CENTER, True), ("3개 AI 중 1표만 weak 선정", STYLE_DEFAULT, False)],
        [("다중 AI 대기 행 수", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!W2:W' + str(_last) + ',"대기(다중AI 미완)")', STYLE_CENTER, True), ("3개 모델 모두 적재 전 잠정 상태", STYLE_DEFAULT, False)],
        [("QLoRA 등급 A (전문가 확정)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!AB2:AB' + str(_last) + ',"A")', STYLE_CENTER, True), ("SFT v1 가중치 1.0", STYLE_DEFAULT, False)],
        [("QLoRA 등급 B (3-AI 합의)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!AB2:AB' + str(_last) + ',"B")', STYLE_CENTER, True), ("SFT v1 가중치 1.0 (not_covered 0.5)", STYLE_DEFAULT, False)],
        [("QLoRA 등급 C (단독/검토대기)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!AB2:AB' + str(_last) + ',"C")', STYLE_CENTER, True), ("전문가 검토 또는 미제출 대기; 학습 가중치 0", STYLE_DEFAULT, False)],
        [("전문가 검토 필요 행 수(노란색 음영)", STYLE_YELLOW_BOLD, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!AC2:AC' + str(_last) + ',"Y")', STYLE_YELLOW_BOLD, True), ("노란색 음영(#FFF59D) 행: 1/3 이견·근거 부족·S5b 이견·희귀속성 등 사람 검토 필수", STYLE_YELLOW, False)],
        [("QLoRA 등급 X (학습 마스크)", STYLE_DEFAULT, False), ('=COUNTIF(\'3AI_40속성_통합판정\'!AB2:AB' + str(_last) + ',"X")', STYLE_CENTER, True), ("근거 부족·검증 실패·미해결 감사 이견", STYLE_DEFAULT, False)],
        [("희귀 속성 목록 (10종)", STYLE_DEFAULT, False), (", ".join(RARE_ATTRIBUTES), STYLE_DEFAULT, False), ("3건 이하 문맥 변형 증강 후보(가짜 양성 합성 금지)", STYLE_DEFAULT, False)],
    ]
    s1_widths = [32, 26, 68]

    # Sheet 2: 사건_메타_원장 (38 rows)
    s2_headers = [
        "관리번호", "사건ID", "보고서번호", "발생일", "Split", "PDF쪽수", "OCR쪽수",
        "한글비율", "문단수", "PDF_SHA256",
        "Gemini_상태", "Gemini_weak", "Gemini_S5a", "Gemini_보고서글자",
        "Claude_상태", "Claude_weak", "ChatGPT_상태", "ChatGPT_weak",
    ]
    s2_rows: List[List[Tuple[Any, int, bool]]] = [[(h, STYLE_HEADER, False) for h in s2_headers]]
    for c in registry["cases"]:
        qid = c["queue_id"]
        m_info = manifest_by_qid.get(qid, {})
        g_map = model_case_data["gemini"].get(qid)
        c_map = model_case_data["claude"].get(qid)
        o_map = model_case_data["chatgpt"].get(qid)
        g_status = "COMPLETED" if g_map else "PENDING"
        c_status = "COMPLETED" if c_map else "PENDING"
        o_status = "COMPLETED" if o_map else "PENDING"
        g_weak = sum(1 for a in g_map.values() if a["decision"] == "weak") if g_map else ""
        c_weak = sum(1 for a in c_map.values() if a["decision"] == "weak") if c_map else ""
        o_weak = sum(1 for a in o_map.values() if a["decision"] == "weak") if o_map else ""
        g_s5a_ok = "PASS" if model_s5a["gemini"].get(qid, {}).get("passed") else ("" if not g_map else "FAIL")
        rep_path = models_root / "gemini" / "cases" / qid / "report.md"
        rep_chars = len(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else ""

        s2_rows.append([
            (qid, STYLE_CENTER, False),
            (c["event_id"], STYLE_CENTER, False),
            (c["report_number"], STYLE_CENTER, False),
            (c["event_date"], STYLE_CENTER, False),
            (splits.get(qid, ""), STYLE_CENTER, False),
            (m_info.get("actual_pdf_pages", c["expected_pdf_pages"]), STYLE_CENTER, False),
            (m_info.get("ocr_page_count", 0), STYLE_CENTER, False),
            (m_info.get("hangul_ratio", ""), STYLE_CENTER, False),
            (m_info.get("paragraph_count", ""), STYLE_CENTER, False),
            (m_info.get("actual_sha256", c["expected_sha256"]), STYLE_DEFAULT, False),
            (g_status, STYLE_NOT_WEAK if g_status == "COMPLETED" else STYLE_PENDING, False),
            (g_weak, STYLE_CENTER, False),
            (g_s5a_ok, STYLE_CENTER, False),
            (rep_chars, STYLE_CENTER, False),
            (c_status, STYLE_NOT_WEAK if c_status == "COMPLETED" else STYLE_PENDING, False),
            (c_weak, STYLE_CENTER, False),
            (o_status, STYLE_NOT_WEAK if o_status == "COMPLETED" else STYLE_PENDING, False),
            (o_weak, STYLE_CENTER, False),
        ])
    s2_widths = [11, 13, 14, 12, 10, 10, 10, 10, 10, 66, 13, 12, 12, 16, 13, 12, 13, 13]

    # Sheet 4: 3AI_전체_상세근거 (Gemini + Claude + ChatGPT 모든 상세 인용·사유·S5b 감사)
    s4_headers = [
        "모델", "검토키", "관리번호", "사건ID", "속성코드", "속성명", "판정", "근거수준", "연결원인ID",
        "문단ID", "절", "인쇄쪽", "PDF쪽", "원문인용(quote)", "판정사유(reason)",
        "S5b_경로", "S5b_감사의견", "전문가검토필요",
    ]
    s4_rows: List[List[Tuple[Any, int, bool]]] = [[(h, STYLE_HEADER, False) for h in s4_headers]]
    for c in registry["cases"]:
        qid = c["queue_id"]
        for m_name, m_label in (("gemini", "Gemini"), ("claude", "Claude"), ("chatgpt", "ChatGPT")):
            m_map = model_case_data[m_name].get(qid)
            if not m_map:
                continue
            s5b_map = model_s5b[m_name].get(qid, {})
            for code in ordered_codes:
                row = m_map[code]
                if row["decision"] == "not_weak" and not row.get("evidence"):
                    continue
                rkey = f"{qid}-{code}"
                is_expert = rkey in expert_keys
                s5b_item = s5b_map.get(code, {})
                s5b_route = s5b_item.get("route", "") + (" → 권고 수용·반영" if s5b_item.get("resolution_note") else "")
                s5b_note = s5b_item.get("audit_note", "") + ("\n[작성자 검토] " + s5b_item["resolution_note"] if s5b_item.get("resolution_note") else "")
                st_def = STYLE_YELLOW if is_expert else STYLE_DEFAULT
                st_ctr = STYLE_YELLOW_CENTER if is_expert else STYLE_CENTER
                st_wrp = STYLE_YELLOW_WRAP if is_expert else STYLE_WRAP
                st_need = STYLE_YELLOW_BOLD if is_expert else STYLE_CENTER

                evs = row.get("evidence") or [{"para_id": "", "section": "", "print_page": "", "pdf_page": "", "quote": ""}]
                for ev in evs:
                    s4_rows.append([
                        (m_label, st_ctr, False),
                        (rkey, st_ctr, False),
                        (qid, st_ctr, False),
                        (c["event_id"], st_ctr, False),
                        (code, st_ctr, False),
                        (attr_meta[code]["name"], st_def, False),
                        (row["decision"], _decision_style(row["decision"]), False),
                        (row["evidence_level"], st_ctr, False),
                        (", ".join(row.get("cause_ids", [])), st_ctr, False),
                        (ev.get("para_id", ""), st_ctr, False),
                        (ev.get("section", ""), st_ctr, False),
                        (ev.get("print_page", ""), st_ctr, False),
                        (ev.get("pdf_page", ""), st_ctr, False),
                        (ev.get("quote", ""), st_wrp, False),
                        (row["reason"], st_wrp, False),
                        (s5b_route, st_ctr, False),
                        (s5b_note, st_wrp, False),
                        ("Y" if is_expert else "N", st_need, False),
                    ])
    s4_widths = [10, 18, 11, 13, 10, 18, 13, 12, 13, 19, 12, 9, 9, 50, 44, 12, 36, 14]

    # Sheet 5: 전문가_검토큐 (전체 노란색 음영 + 3-AI 사유/인용 + 전문가 판정 입력란)
    s5_headers = [
        "우선순위", "검토키", "관리번호", "사건ID", "속성코드", "속성명",
        "Gemini", "Claude", "ChatGPT", "현재분류", "S5b플래그",
        "Gemini_사유", "Claude_사유", "ChatGPT_사유", "대표인용",
        "전문가_판정", "전문가_사유", "검토자", "검토일",
    ]
    s5_rows: List[List[Tuple[Any, int, bool]]] = [[(h, STYLE_HEADER, False) for h in s5_headers]]
    for it in expert_q.get("items", []):
        qid = it["case_id"]
        code = it["attribute"]
        g_rsn = model_case_data["gemini"].get(qid, {}).get(code, {}).get("reason", "")
        c_rsn = model_case_data["claude"].get(qid, {}).get(code, {}).get("reason", "")
        o_rsn = model_case_data["chatgpt"].get(qid, {}).get(code, {}).get("reason", "")
        s5_rows.append([
            (it["priority"], STYLE_YELLOW_CENTER, False),
            (it["review_key"], STYLE_YELLOW_CENTER, False),
            (qid, STYLE_YELLOW_CENTER, False),
            (it["event_id"], STYLE_YELLOW_CENTER, False),
            (code, STYLE_YELLOW_CENTER, False),
            (it["attribute_name"], STYLE_YELLOW, False),
            (it["votes"].get("gemini") or "", _decision_style(it["votes"].get("gemini")), False),
            (it["votes"].get("claude") or "", _decision_style(it["votes"].get("claude")), False),
            (it["votes"].get("chatgpt") or "", _decision_style(it["votes"].get("chatgpt")), False),
            (it["final_status"], STYLE_YELLOW_BOLD, False),
            (", ".join(it["s5b_flags"]), STYLE_YELLOW_WRAP, False),
            (g_rsn, STYLE_YELLOW_WRAP, False),
            (c_rsn, STYLE_YELLOW_WRAP, False),
            (o_rsn, STYLE_YELLOW_WRAP, False),
            (it.get("deciding_quote") or "", STYLE_YELLOW_WRAP, False),
            ("", STYLE_YELLOW_BOLD, False),
            ("", STYLE_YELLOW_WRAP, False),
            ("", STYLE_YELLOW_CENTER, False),
            ("", STYLE_YELLOW_CENTER, False),
        ])
    s5_widths = [10, 18, 11, 13, 10, 18, 12, 12, 12, 20, 26, 40, 40, 40, 48, 13, 30, 12, 12]

    exports_root.mkdir(parents=True, exist_ok=True)
    xlsx_path = exports_root / (f"OPIS_{SET_NAME}_3AI_Master.xlsx" if IS_HOLDOUT else "OPIS_Gold_Benchmarks_3AI_Master.xlsx")
    exports_root.mkdir(parents=True, exist_ok=True)
    write_xlsx(
        [
            ("요약_대시보드", s1_rows, s1_widths, 3),
            ("사건_메타_원장", s2_rows, s2_widths, 1),
            ("3AI_40속성_통합판정", s3_rows, s3_widths, 1),
            ("3AI_전체_상세근거", s4_rows, s4_widths, 1),
            ("전문가_검토큐", s5_rows, s5_widths, 1),
        ],
        xlsx_path,
    )

    csv_path = exports_root / "three_ai_matrix.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        for r in csv_rows:
            writer.writerow([sanitize_formula_cell(c) for c in r])

    return xlsx_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 5-sheet 3-AI Master Excel workbook.")
    parser.parse_args()
    out = build_master_excel()
    print(f"Generated Excel workbook: {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
