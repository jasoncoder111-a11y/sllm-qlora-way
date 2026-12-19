"""test15 사람 검수 파일 만들기: 50건 전수 + 근거 부족 198건 중 무작위 40건 (2026-12-19 결정).

  python projects/sllm-qlora-way/eval/make_review_sheet.py --repo ~/Documents/opis-test15 --out_dir <폴더>

만드는 것: OPIS_test15_검수90.xlsx, review90_manifest.json(검토키별 구분·시드·입력 해시)
이미 있으면 덮어쓰지 않는다(검수자가 적은 판정을 지키기 위해).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opis_ta as T  # noqa: E402

SEED, SAMPLE_N = 0, 40
MODELS = [("gemini", "Gemini"), ("claude", "Claude"), ("chatgpt", "ChatGPT")]


def select(items: list[dict], seed: int = SEED, n: int = SAMPLE_N) -> tuple[list[dict], list[dict], list[dict]]:
    """검토큐 → (전수, 표본, 표본에서 빠진 행). 취약 표나 감사 이견이 있으면 전수."""
    full = [q for q in items if "weak" in q["votes"].values() or q["s5b_flags"]]
    keys = {q["review_key"] for q in full}
    rest = sorted((q for q in items if q["review_key"] not in keys), key=lambda q: q["review_key"])
    sample = random.Random(seed).sample(rest, n)
    picked = {q["review_key"] for q in sample}
    return full, sample, [q for q in rest if q["review_key"] not in picked]


def quotes(rec: dict, key: str) -> str:
    return "\n".join(f"[{e['para_id']}] {' '.join(e['quote'].split())}" for e in rec.get(key) or [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out_dir", required=True)
    a = ap.parse_args()
    repo, out = Path(a.repo).expanduser(), Path(a.out_dir).expanduser()
    xlsx, man = out / "OPIS_test15_검수90.xlsx", out / "review90_manifest.json"
    if xlsx.exists() or man.exists():
        print(f"[중단] 이미 있음: {out}", file=sys.stderr)
        return 1
    qpath = repo / "gold/test15/consensus/expert_queue.json"
    full, sample, rest = select(json.loads(qpath.read_text(encoding="utf-8"))["items"])
    tax = {t["code"]: t for t in T.load_taxonomy()}
    order = {c: i for i, c in enumerate(tax)}
    rows = sorted(full + sample, key=lambda q: (q["case_id"], order[q["attribute"]]))

    cache: dict[tuple[str, str], dict] = {}

    def rec(m: str, case: str, code: str) -> dict:
        if (m, case) not in cache:
            p = repo / f"models/{m}/cases/{case}/s3b_attributes.verified.json"
            cache[m, case] = {x["attribute"]: x for x in json.loads(p.read_text(encoding="utf-8"))["attributes"]}
        return cache[m, case][code]

    wb = Workbook()
    g = wb.active
    g.title = "안내"
    for line in [
        "OPIS test15 사람 검수 (90건)",
        "노란 칸만 채웁니다: 전문가_판정, 전문가_사유, 검토자, 검토일. 취약이면 근거_문단ID와 근거_인용도 적습니다.",
        "weak = 보고서 원문에 그 속성 정의와 반대되는 행동·조건이 있고 그대로 인용할 수 있다.",
        "not_weak = 보고서를 확인했지만 취약 근거가 없다.",
        "보류 = 혼자 정하기 어렵다. 사유를 적으면 함께 논의해 weak / not_weak로 확정한다.",
        "사건이 일어났다는 사실, 사건의 결과, 사후 개선조치만으로는 취약이 아니다.",
        "AI 의견은 참고용이다. AI 셋이 모두 근거 부족이라고 한 행도 보고서 원문을 직접 확인한다.",
        "근거_인용은 원문을 글자 그대로 200자 이내로 적는다.",
        "이 파일은 test 정답이므로 공개 저장소에 올리거나 학습 데이터로 쓰지 않는다.",
    ]:
        g.append([line])
    g.column_dimensions["A"].width = 110
    g["A1"].font = Font(bold=True, size=14)

    ws = wb.create_sheet("검수")
    entry = ["전문가_판정", "전문가_사유", "근거_문단ID", "근거_인용", "검토자", "검토일"]
    head = ["검토키", "관리번호", "사건ID", "속성코드", "속성명", "속성_정의", *entry]
    for _, name in MODELS:
        head += [f"{name}_판정", f"{name}_사유", f"{name}_근거", f"{name}_반대근거"]
    ws.append(head)
    for q in rows:
        line = [q["review_key"], q["case_id"], q["event_id"], q["attribute"], q["attribute_name"],
                tax[q["attribute"]]["definition"], *[None] * len(entry)]
        for m, _ in MODELS:
            r = rec(m, q["case_id"], q["attribute"])
            assert r["decision"] == q["votes"][m], q["review_key"]
            line += [r["decision"], r["reason"], quotes(r, "evidence"), quotes(r, "counter_evidence")]
        ws.append(line)
    yellow, gray = PatternFill("solid", fgColor="FFF2CC"), PatternFill("solid", fgColor="D9E1F2")
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), gray
        name = str(c.value)
        wide = name.endswith(("사유", "근거", "정의", "인용"))
        ws.column_dimensions[c.column_letter].width = 42 if wide else 15
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if c.data_type == "f":
                c.data_type = "s"
            if head[c.column - 1] in entry:
                c.fill = yellow
    dv = DataValidation(type="list", formula1='"weak,not_weak,보류"', allow_blank=True, showErrorMessage=True)
    ws.add_data_validation(dv)
    dv.add(f"G2:G{len(rows) + 1}")
    ws.freeze_panes, ws.auto_filter.ref = "F2", ws.dimensions

    out.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx)
    man.write_text(json.dumps({
        "seed": SEED, "queue_sha256": hashlib.sha256(qpath.read_bytes()).hexdigest(),
        "counts": {"full": len(full), "sample": len(sample), "unsampled": len(rest)},
        "rule": "표본에서 weak가 1건이라도 나오면 unsampled도 전수 검수. 없으면 unsampled는 not_weak.",
        "full": sorted(q["review_key"] for q in full),
        "sample": sorted(q["review_key"] for q in sample),
        "unsampled": [q["review_key"] for q in rest],
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"전수 {len(full)} + 표본 {len(sample)} = {len(rows)}행, 미표본 {len(rest)} → {xlsx}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
