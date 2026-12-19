"""기존 38건 + test15 15건을 한 엑셀(기존 5시트 양식)로 합친다.

  python projects/sllm-qlora-way/eval/make_combined_review.py --repo ~/Documents/opis-test15 \
      --manifest <review90_manifest.json> --out <파일.xlsx>

저장소 원본은 고치지 않는다(임시 복사본에서 통합). 출력이 이미 있으면 덮어쓰지 않는다.
전문가_검토큐 시트에 용도(train·valid / test)와 검수대상(필수 / 선택)을 붙이고 필수를 위로 올린다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opis_ta as T  # noqa: E402
from make_review_sheet import MODELS, quotes  # noqa: E402

SET = "all53"
J = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))  # noqa: E731
W = lambda p, d: Path(p).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")  # noqa: E731


def main() -> int:
    ap = argparse.ArgumentParser()
    for k in ("--repo", "--manifest", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    repo, out = Path(a.repo).expanduser(), Path(a.out).expanduser()
    if out.exists():
        print(f"[중단] 이미 있음: {out}", file=sys.stderr)
        return 1
    man = J(Path(a.manifest).expanduser())
    need15 = set(man["full"]) | set(man["sample"])
    warnings.filterwarnings("ignore", module="openpyxl")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "repo"
        for d in ("scripts", "standards", "schemas", "prompts", "index", "models"):
            shutil.copytree(repo / d, tmp / d, ignore=shutil.ignore_patterns("__pycache__", "*.zip"))
        ix = tmp / "index"
        (ix / SET).mkdir()
        r38, r15 = J(ix / "drive_sources_38.json"), J(ix / "drive_sources_test15.json")
        W(ix / f"drive_sources_{SET}.json", {**r38, "cases": r38["cases"] + r15["cases"], "total_unique_cases": 53})
        m38, m15 = J(ix / "manifest.json"), J(ix / "test15/manifest.json")
        W(ix / SET / "manifest.json", {**m38, "cases": m38["cases"] + m15["cases"]})
        s38, s15 = J(ix / "splits.json"), J(ix / "test15/splits.json")
        W(ix / SET / "splits.json", {"case_to_split": {**s38["case_to_split"], **s15["case_to_split"]}})
        env = {**os.environ, "OPIS_REGISTRY": f"drive_sources_{SET}.json"}
        for s in ("aggregate_3ai.py", "build_excel.py"):
            subprocess.run([sys.executable, f"scripts/{s}"], cwd=tmp, env=env, check=True)

        # 합친 결과가 이미 커밋된 두 통합 결과와 같은지 확인
        got = J(tmp / f"gold/{SET}/consensus/three_ai_matrix.json")["rows"]
        want = [r for p in ("gold", "gold/test15") for r in J(repo / p / "consensus/three_ai_matrix.json")["rows"]]
        key = lambda r: r["review_key"]  # noqa: E731
        if sorted(got, key=key) != sorted(want, key=key):
            raise SystemExit("[오류] 합친 통합판정이 기존 결과와 다름")
        wb = openpyxl.load_workbook(tmp / f"exports/{SET}/OPIS_{SET}_3AI_Master.xlsx")

    for row in wb["요약_대시보드"].iter_rows():
        for c in row:
            if isinstance(c.value, str) and "학습 사용 금지" in c.value:
                c.value = "기존 38건(train·valid) + test15 15건(ROOT-101~115, 학습 사용 금지)"

    ws = wb["전문가_검토큐"]
    tax = {t["code"]: t for t in T.load_taxonomy()}
    old = list(ws.iter_rows(values_only=True))
    head, rows = list(old[0]), [dict(zip(old[0], r)) for r in old[1:]]
    entry = ["전문가_판정", "전문가_사유", "근거_문단ID", "근거_인용", "검토자", "검토일"]
    new_head = ["검수대상", "용도", "검토키", "관리번호", "사건ID", "속성코드", "속성명", "속성_정의", *entry]
    for _, n in MODELS:
        new_head += [n, f"{n}_사유", f"{n}_근거", f"{n}_반대근거"]
    new_head += ["현재분류", "S5b플래그", "우선순위"]
    assert set(head) - set(new_head) <= {"대표인용"}
    cache: dict = {}
    for r in rows:
        case, code = r["관리번호"], r["속성코드"]
        is_test = int(case[5:]) >= 101
        must = r["검토키"] in need15 if is_test else bool("weak" in (r["Gemini"], r["Claude"], r["ChatGPT"]) or r["S5b플래그"])
        r.update(검수대상="필수" if must else "선택", 용도="test" if is_test else "train·valid", 속성_정의=tax[code]["definition"])
        for m, n in MODELS:
            if (m, case) not in cache:
                d = J(repo / f"models/{m}/cases/{case}/s3b_attributes.verified.json")
                cache[m, case] = {x["attribute"]: x for x in d["attributes"]}
            x = cache[m, case][code]
            assert x["decision"] == r[n], r["검토키"]
            r[f"{n}_근거"], r[f"{n}_반대근거"] = quotes(x, "evidence"), quotes(x, "counter_evidence")
    order = {c: i for i, c in enumerate(tax)}
    rows.sort(key=lambda r: (r["검수대상"] != "필수", r["관리번호"], order[r["속성코드"]]))

    pos, title = wb.sheetnames.index(ws.title), ws.title
    wb.remove(ws)
    ws = wb.create_sheet(title, pos)
    ws.append(new_head)
    yellow, blue = PatternFill("solid", fgColor="FFF2CC"), PatternFill("solid", fgColor="D9E1F2")
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), blue
        ws.column_dimensions[c.column_letter].width = 42 if c.value.endswith(("사유", "근거", "정의", "인용")) else 14
    top = Alignment(wrap_text=True, vertical="top")
    for i, r in enumerate(rows, 2):
        for j, h in enumerate(new_head, 1):
            c = ws.cell(i, j, r.get(h) or None)
            c.alignment = top
            if c.data_type == "f":
                c.data_type = "s"
            if h in entry:
                c.fill = yellow
    dv = DataValidation(type="list", formula1='"weak,not_weak,보류"', allow_blank=True, showErrorMessage=True)
    ws.add_data_validation(dv)
    col = ws.cell(1, new_head.index("전문가_판정") + 1).column_letter
    dv.add(f"{col}2:{col}{len(rows) + 1}")
    ws.freeze_panes, ws.auto_filter.ref = "H2", ws.dimensions
    wb.active = pos
    for s in wb:
        s.sheet_view.tabSelected = s.title == title
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{len(rows)}행(필수 {sum(r['검수대상'] == '필수' for r in rows)}) → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
