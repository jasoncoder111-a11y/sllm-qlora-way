"""test15 정답 600행 만들기: 3-AI 합의 352행(ai_consensus) + 트랙 F 248행(ai_panel).

  python projects/sllm-qlora-way/eval/build_test_labels.py --repo ~/Documents/opis-test15 \
      --track_f <trackF_labels.jsonl> --out projects/sllm-qlora-way/data/test15_labels_trackF.jsonl

출력은 opis_ta.py build --labels 형식. 합의 취약 행의 사유·근거는 취약 표를 준 모델 중 원문에 그대로 있는
인용(200자 이내)이 남는 첫 모델(gemini → claude → chatgpt)의 것을 최대 3개 쓴다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opis_ta as T  # noqa: E402

MODELS = ("gemini", "claude", "chatgpt")


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    for k in ("--repo", "--track_f", "--out"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    repo = Path(a.repo).expanduser()
    matrix = json.loads((repo / "gold/test15/consensus/three_ai_matrix.json").read_text(encoding="utf-8"))["rows"]
    panel = {(x["case_id"], x["attribute"]): x for x in jl(Path(a.track_f).expanduser())}
    paras, recs, out = {}, {}, []
    for r in matrix:
        key = case, code = r["case_id"], r["attribute"]
        if case not in paras:
            paras[case] = {p["para_id"]: p["text"] for p in T.load_paragraphs(repo / "data/preprocessed", case)}
        if not r["final_status"].startswith("CONFIRMED"):
            x = panel.pop(key)  # 없으면 KeyError: 빠진 행을 조용히 넘기지 않는다
            assert x["source"] == "ai_panel", key
            out.append(x)
            continue
        assert key not in panel, f"합의 행이 트랙 F에도 있음: {key}"
        weak = r["final_status"] == "CONFIRMED_WEAK"
        row = {"case_id": case, "attribute": code, "vulnerable": weak, "rationale": "", "evidence": [],
               "source": "ai_consensus", "generator": "+".join(m for m in MODELS if r["votes"][m] == ("weak" if weak else "not_weak"))}
        for m in MODELS if weak else ():
            if r["votes"][m] != "weak":
                continue
            if (m, case) not in recs:
                d = json.loads((repo / f"models/{m}/cases/{case}/s3b_attributes.verified.json").read_text(encoding="utf-8"))
                recs[m, case] = {v["attribute"]: v for v in d["attributes"]}
            v = recs[m, case][code]
            ev = [{"span_id": e["para_id"], "quote": e["quote"]} for e in v["evidence"]
                  if len(e["quote"]) <= 200 and T.check_quote(e["para_id"], e["quote"], paras[case]) == "exact"][:3]
            if ev:
                row.update(rationale=v["reason"], evidence=ev)
                break
        assert not weak or row["evidence"], f"근거 없는 취약 행: {key}"
        out.append(row)
    assert not panel, f"쓰이지 않은 트랙 F 행: {list(panel)[:5]}"
    assert len(out) == len({(x["case_id"], x["attribute"]) for x in out}) == 600
    p = Path(a.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), encoding="utf-8")
    print(f"{len(out)}행 → {p}", dict(Counter((x["source"], x["vulnerable"]) for x in out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
