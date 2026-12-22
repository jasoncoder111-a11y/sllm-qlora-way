"""53건(기존 38건 + test15 15건) × 40속성 = 2,120행을 사람 최종 확정용 엑셀 하나로 모은다.

  python projects/sllm-qlora-way/eval/make_final_review.py --repo ~/Documents/opis-test15 \
      --track_f_train <trackF_out_train을 푼 out> --track_f_test <trackF_out_extra를 푼 out> \
      --data_dir projects/sllm-qlora-way/data --out <파일.xlsx>

한 행에 3-AI(Gemini·Claude·ChatGPT) 판정·사유·근거, 페이블 검수자 A·B·C와 조정자(D), 지금 데이터셋에 쓰는
정답과 그 출처를 나란히 둔다. 사람은 노란 칸(최종_판정 등)만 적는다.
- trackF_out_extra의 trackF_labels.jsonl은 test 90행 + 추가 158행 = 248행으로 test 검토큐 전부다.
- 지금 정답은 build_train_valid.py, build_test_labels.py와 같은 규칙으로 다시 계산하고, 저장된 정답 파일과 대조한다.
저장소 원본은 고치지 않는다. 출력이 이미 있으면 덮어쓰지 않는다(사람이 적은 판정을 지키기 위해).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opis_ta as T  # noqa: E402

MODELS = [("gemini", "Gemini"), ("claude", "Claude"), ("chatgpt", "ChatGPT")]
PANEL = ["A", "B", "C"]
RULE_NOT_WEAK = ("WE", "RC")
DEC = {"weak": "weak", "not_weak": "not_weak", "insufficient": "근거부족"}
J = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))  # noqa: E731
JL = lambda p: [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]  # noqa: E731


def quotes(items: list[dict] | None) -> str:
    return "\n".join(f"[{e.get('para_id') or e.get('span_id')}] {' '.join(e['quote'].split())}" for e in items or [])


def clean(v):
    return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("--repo", "--track_f_train", "--track_f_test", "--data_dir", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    repo, out, data = Path(a.repo).expanduser(), Path(a.out).expanduser(), Path(a.data_dir)
    tf = {"train": Path(a.track_f_train).expanduser(), "test": Path(a.track_f_test).expanduser()}
    if out.exists():
        print(f"[중단] 이미 있음: {out}", file=sys.stderr)
        return 1

    matrix = J(repo / "gold/consensus/three_ai_matrix.json")["rows"] + J(repo / "gold/test15/consensus/three_ai_matrix.json")["rows"]
    assert len(matrix) == 2120
    panel = {(x["case_id"], x["attribute"]): x for s in tf.values() for x in JL(s / "trackF_labels.jsonl")}
    assert len(panel) == 124 + 248, len(panel)
    splits = J(data / "splits.json")
    side = {c: k for k, v in splits["groups"].items() for c in v}
    dropped = {(c, code): why for c, code, why in splits["train_dropped"]}
    saved = {(x["case_id"], x["attribute"]): x["vulnerable"] for f in ("train38_labels_trackF.jsonl", "test15_labels_trackF.jsonl")
             for x in JL(data / f)}
    tax = {t["code"]: t for t in T.load_taxonomy()}
    order = {c: i for i, c in enumerate(tax)}

    meta = {}
    combined = repo / "exports/test15/review/OPIS_53건_3AI_검수통합.xlsx"
    s5b: dict[str, str] = {}
    if combined.exists():
        wb0 = openpyxl.load_workbook(combined, read_only=True)
        rows0 = list(wb0["전문가_검토큐"].iter_rows(values_only=True))
        s5b = {r[rows0[0].index("검토키")]: r[rows0[0].index("S5b플래그")] for r in rows0[1:]}
        m0 = list(wb0["사건_메타_원장"].iter_rows(values_only=True))
        meta = {r[0]: dict(zip(m0[0], r)) for r in m0[1:] if r[0]}

    cache: dict = {}

    def model_item(m: str, case: str, code: str) -> dict:
        if (m, case) not in cache:
            cache[m, case] = {x["attribute"]: x for x in J(repo / f"models/{m}/cases/{case}/s3b_attributes.verified.json")["attributes"]}
        return cache[m, case][code]

    def raw_item(who: str, case: str, code: str) -> dict | None:
        is_test = int(case[5:]) >= 101
        root = tf["test" if is_test else "train"] / "raw" / who
        for prefix in (("test", "extra") if is_test else ("train",)):
            p = root / f"{prefix}_{case}.json"
            if p.exists():
                key = (who, p.name)
                if key not in cache:
                    cache[key] = J(p)["items"]
                if code in cache[key]:
                    return cache[key][code]
        return None

    rows, n_saved_checked = [], 0
    for r in sorted(matrix, key=lambda r: (r["case_id"], order[r["attribute"]])):
        case, code = r["case_id"], r["attribute"]
        key, is_test = (case, code), int(case[5:]) >= 101
        use = "test" if is_test else side[case]
        p, st, votes = panel.get(key), r["final_status"], r["votes"]
        if p:
            cur, src = ("weak" if p["vulnerable"] else "not_weak"), f"페이블 검수({p['panel_agreement']})"
        elif st.startswith("CONFIRMED"):
            cur, src = ("weak" if st == "CONFIRMED_WEAK" else "not_weak"), "3-AI 합의"
        elif not is_test and r["principle"] in RULE_NOT_WEAK:
            assert "weak" not in votes.values(), key
            cur, src = "not_weak", "규칙(WE·RC, 취약 0표)"
        else:
            assert not is_test, key
            cur, src = "", "미검수(데이터셋 제외)"
        if key in saved:
            assert saved[key] == (cur == "weak"), key
            n_saved_checked += 1
        if not cur:
            used = "제외"
        elif key in dropped:
            used = f"train에서 뺌({dropped[key]})"
        else:
            used = use

        wv = r["weak_votes"]
        if p and ((cur == "weak" and wv == 0) or (cur == "not_weak" and wv >= 2)):
            pri, kind = 1, "AI 간 충돌(3-AI 다수와 페이블이 다름)"
        elif p and p["panel_agreement"] != "일치":
            pri, kind = 1, "AI 간 충돌(페이블 검수자끼리 이견)"
        elif p:
            pri, kind = 2, "페이블 검수(검수자 일치)"
        elif not cur or src.startswith("규칙"):
            pri, kind = 3, "AI 검수 없음"
        else:
            pri, kind = 4, "3-AI 합의"

        row = {"우선순위": pri, "검토_구분": kind, "검토키": r["review_key"], "사건ID": case, "사건번호": r.get("event_id"),
               "용도": use, "원칙": r["principle"], "속성코드": code, "속성명": tax[code]["name"], "속성_정의": tax[code]["definition"],
               "현재_정답": cur or "(없음)", "정답_출처": src, "데이터셋_반영": used,
               "3AI_상태": st, "3AI_취약표": wv, "S5b플래그": s5b.get(r["review_key"])}
        for m, name in MODELS:
            x = model_item(m, case, code)
            assert x["decision"] == votes[m], key
            row.update({name: DEC.get(x["decision"], x["decision"]), f"{name}_확신도": x.get("confidence"), f"{name}_사유": x.get("reason"),
                        f"{name}_근거": quotes(x.get("evidence")), f"{name}_반대근거": quotes(x.get("counter_evidence"))})
        if p:
            row.update({"페이블_최종": cur, "페이블_최종사유": p["rationale"], "페이블_최종근거": quotes(p["evidence"])})
            for who in PANEL:
                x = raw_item(who, case, code)
                assert x, (who, key)
                row.update({f"페이블{who}": DEC.get(x["decision"], x["decision"]), f"페이블{who}_확신도": x.get("confidence"),
                            f"페이블{who}_사유": x.get("reason"), f"페이블{who}_근거": quotes(x.get("evidence")),
                            f"페이블{who}_반대근거": quotes(x.get("counter_evidence"))})
            d = raw_item("D", case, code)
            if p["panel_agreement"] != "일치":
                assert d, key
            if d:
                row.update({"조정자_판정": DEC.get(d["decision"], d["decision"]), "조정자_사유": d.get("reason")})
        rows.append(row)
    assert n_saved_checked == len(saved) == 124 + 600, (n_saved_checked, len(saved))

    entry = ["최종_판정", "최종_사유", "최종_근거문단ID", "최종_근거인용", "검토자", "검토일", "메모"]
    head = ["우선순위", "검토_구분", "검토키", "사건ID", "사건번호", "용도", "원칙", "속성코드", "속성명", "속성_정의",
            "현재_정답", "정답_출처", "데이터셋_반영", *entry, "3AI_상태", "3AI_취약표", "S5b플래그"]
    for _, n in MODELS:
        head += [n, f"{n}_확신도", f"{n}_사유", f"{n}_근거", f"{n}_반대근거"]
    head += ["페이블_최종", "페이블_최종사유", "페이블_최종근거"]
    for who in PANEL:
        head += [f"페이블{who}", f"페이블{who}_확신도", f"페이블{who}_사유", f"페이블{who}_근거", f"페이블{who}_반대근거"]
    head += ["조정자_판정", "조정자_사유"]
    group_fill = {**{h: "D9E1F2" for h in head[:13]}, **{h: "FFE699" for h in entry},
                  **{h: "E2EFDA" for h in head if h.startswith(("3AI", "S5b", "Gemini", "Claude", "ChatGPT"))},
                  **{h: "FCE4D6" for h in head if h.startswith(("페이블", "조정자"))}}

    wb = openpyxl.Workbook()
    guide = wb.active
    guide.title = "읽는법"
    cnt = Counter(r["검토_구분"] for r in rows)
    lines = [
        "OPIS 53건 최종 확정 검토표 (기존 38건 ROOT-001~038 + test15 ROOT-101~115, 각 40속성 = 2,120행)",
        "",
        "작업: '최종확정' 시트에서 노란 칸만 적습니다. 최종_판정은 목록에서 weak / not_weak / 보류 중 하나를 고릅니다.",
        "판정 근거로 문단ID를 적으면 같은 행의 AI 근거 칸에 있는 [문단ID]와 맞춰 볼 수 있습니다.",
        "",
        "열 묶음",
        "- 파랑: 행 정보와 지금 데이터셋에 쓰는 정답(현재_정답, 정답_출처, 데이터셋_반영)",
        "- 노랑: 사람이 적는 칸",
        "- 초록: 3-AI(Gemini·Claude·ChatGPT) 판정·확신도·사유·근거·반대근거. 3AI_상태는 통합 규칙의 결과",
        "- 주황: 페이블 검수(claude-fable-5-2). 검수자 A·B·C가 따로 보고, 의견이 갈리면 조정자가 정함. 페이블_최종이 그 결과",
        "",
        "우선순위(필터로 골라 보세요)",
        f"- 1 AI 간 충돌: 3-AI 다수와 페이블이 다르거나 페이블 검수자끼리 이견 ({sum(v for k, v in cnt.items() if k.startswith('AI 간'))}행)",
        f"- 2 페이블 검수, 검수자 일치 ({cnt['페이블 검수(검수자 일치)']}행)",
        f"- 3 AI 검수 없음: 기존 38건 중 검토큐였으나 페이블이 보지 않은 행. WE·RC는 규칙으로 not_weak, 나머지는 데이터셋에서 뺌 ({cnt['AI 검수 없음']}행)",
        f"- 4 3-AI 합의: 2표 이상으로 확정된 행 ({cnt['3-AI 합의']}행)",
        "",
        "주의",
        "- 지금 정답은 모두 AI가 정한 것이고 사람이 확정한 행은 없습니다.",
        "- test(ROOT-101~115) 정답을 바꾸면 eval/FROZEN.md를 v2로 다시 고정해야 하며 v1 점수와 비교하지 않습니다.",
        "- train·valid 정답을 바꾸면 데이터셋을 다시 만들고 학습도 다시 해야 합니다.",
        "- 판정 기준: 속성_정의에 맞는 결함이 보고서에 사실로 서술되어 있으면 weak. 추측이나 일반론만 있으면 not_weak.",
    ]
    for t in lines:
        guide.append([t])
    guide.column_dimensions["A"].width = 120
    guide["A1"].font = Font(bold=True, size=13)

    summ = wb.create_sheet("사건_요약")
    sh = ["사건ID", "사건번호", "발생일", "용도", "현재 weak", "현재 not_weak", "정답 없음",
          "3-AI 합의", "페이블 검수", "규칙", "우선순위1", "최종_판정 입력 수(수식)"]
    summ.append(sh)
    for i, case in enumerate(sorted({r["사건ID"] for r in rows}), 2):
        rs = [r for r in rows if r["사건ID"] == case]
        mm = meta.get(case, {})
        summ.append([case, rs[0]["사건번호"], mm.get("발생일"), rs[0]["용도"],
                     sum(r["현재_정답"] == "weak" for r in rs), sum(r["현재_정답"] == "not_weak" for r in rs),
                     sum(r["현재_정답"] == "(없음)" for r in rs), sum(r["정답_출처"] == "3-AI 합의" for r in rs),
                     sum(r["정답_출처"].startswith("페이블") for r in rs), sum(r["정답_출처"].startswith("규칙") for r in rs),
                     sum(r["우선순위"] == 1 for r in rs), None])
        col_case = openpyxl.utils.get_column_letter(head.index("사건ID") + 1)
        col_dec = openpyxl.utils.get_column_letter(head.index("최종_판정") + 1)
        summ.cell(i, len(sh), f'=COUNTIFS(최종확정!{col_case}:{col_case},A{i},최종확정!{col_dec}:{col_dec},"?*")')
    for c in summ[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="D9E1F2")
        summ.column_dimensions[c.column_letter].width = 13
    summ.freeze_panes = "B2"

    ws = wb.create_sheet("최종확정")
    ws.append(head)
    for j, h in enumerate(head, 1):
        c = ws.cell(1, j)
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor=group_fill.get(h, "D9E1F2"))
        c.alignment = Alignment(wrap_text=True, vertical="center")
        long = h.endswith(("사유", "근거", "정의", "인용", "반대근거")) or h == "메모"
        ws.column_dimensions[c.column_letter].width = 45 if long else (24 if h in ("검토_구분", "정답_출처", "데이터셋_반영") else 11)
    top = Alignment(wrap_text=True, vertical="top")
    yellow = PatternFill("solid", fgColor="FFF2CC")
    rows.sort(key=lambda r: (r["우선순위"], r["사건ID"], order[r["속성코드"]]))
    for i, r in enumerate(rows, 2):
        for j, h in enumerate(head, 1):
            v = clean(r.get(h))
            c = ws.cell(i, j, v if v not in ("", None) else None)
            c.alignment = top
            if isinstance(v, str) and v.startswith("="):
                c.data_type = "s"
            if h in entry:
                c.fill = yellow
        ws.row_dimensions[i].height = 90
    dv = DataValidation(type="list", formula1='"weak,not_weak,보류"', allow_blank=True, showErrorMessage=True)
    ws.add_data_validation(dv)
    col = openpyxl.utils.get_column_letter(head.index("최종_판정") + 1)
    dv.add(f"{col}2:{col}{len(rows) + 1}")
    ws.freeze_panes = "I2"
    ws.auto_filter.ref = ws.dimensions
    wb.active = wb.sheetnames.index("최종확정")
    for s in wb:
        s.sheet_view.tabSelected = s.title == "최종확정"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{len(rows)}행 → {out}")
    print("우선순위", dict(sorted(Counter(r['우선순위'] for r in rows).items())), dict(cnt))
    print("정답 출처", dict(Counter(r["정답_출처"] for r in rows)))
    print("현재 정답", dict(Counter(r["현재_정답"] for r in rows)), "| 저장된 정답 파일과 대조", n_saved_checked, "행 일치")
    return 0


if __name__ == "__main__":
    sys.exit(main())
