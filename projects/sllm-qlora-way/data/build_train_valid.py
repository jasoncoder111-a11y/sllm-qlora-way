"""G2: 기존 38건으로 train·valid JSONL을 만든다. test 사건(ROOT-101~115)은 쓰지 않는다.

  python projects/sllm-qlora-way/data/build_train_valid.py --repo ~/Documents/opis-test15 \
      --track_f <trackF_out_train을 푼 out 폴더> --out_dir projects/sllm-qlora-way/data

정답: 3-AI 합의(ai_consensus) + 트랙 F 검수(ai_panel) + WE·RC 규칙(user_rule).
  검수하지 않은 435행 중 WE·RC 6속성 228행은 비취약으로 넣고(세 AI 취약 0표, 2026-12-19 사용자 결정) 나머지 207행은 뺀다.
입력: test와 같은 코드(opis_ta.py, BM25 4,096 추정 토큰, test 사건 정보가 있는 문단 제외).
분할: 사건 단위. 서로 인용하는 사건(LINKED)은 같은 쪽에 둔다. seed 0부터 차례로 보아
  valid 취약 비율이 전체와 TOL 이내인 첫 seed를 쓴다. 라벨 분포만 보고 고르며 모델 점수는 쓰지 않는다.
정답 글:
  - 비취약은 rationale "" / evidence [] 로 통일한다.
  - 취약의 사유·인용은 한 검수자(모델)의 것을 함께 쓴다. 트랙 F 이견 행은 "의견이 갈렸다"는 조정자 글 대신
    취약으로 본 검수자의 글을 쓴다.
  - 인용은 문장 단위로 넓히고 공백을 한 칸으로 맞춘다.
  - train은 발췌 안에 있는 인용만 남기고, 하나도 없으면 그 행을 뺀다(없는 문단을 인용하도록 가르치지 않기 위해).
    valid는 test처럼 그런 행도 남긴다.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "eval"), str(HERE.parents[2] / "src")]
import opis_ta as T  # noqa: E402
from sqw.data import validate, write_jsonl  # noqa: E402
from sqw.split import split_groups  # noqa: E402

_spec = importlib.util.spec_from_file_location("trackf_review", HERE.parent / "eval/trackf_api/review.py")
TF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(TF)

RULE_NOT_WEAK = ("WE", "RC")
MODELS = ("gemini", "claude", "chatgpt")
LINKED = (("ROOT-003", "ROOT-004"), ("ROOT-011", "ROOT-016"), ("ROOT-012", "ROOT-017"), ("ROOT-024", "ROOT-033"))
RATIOS = {"train": 0.8, "valid": 0.2}
TOL = 0.03
INTERNAL = re.compile(r"(?<![A-Za-z0-9])[CR]\d{1,2}(?!\d)|insufficient|not_weak|weak|의견은|검수자|확신도|신뢰도")  # 검수 과정에서만 쓰는 말


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def clean_reason(text: str) -> str:
    """'…되어 WP1을 weak로 판정한다'는 '…되었다'로 맺고, 내부 기호(C1, R5, weak 등)가 든 문장은 뺀다."""
    text = re.sub(r"되어,? [A-Z]{2}\d[을를]? weak로 판정한다", "되었다", text)
    return " ".join(s for s in re.split(r"(?<=[.])\s+", text.strip()) if s and not INTERNAL.search(s))


def quotes(evidence: list[dict], paras: dict[str, str]) -> list[dict]:
    """원문에 있는 인용만 문장 단위로 넓혀 최대 3개. 넓힌 뒤 겹치는 것은 하나만 남긴다."""
    out: list[dict] = []
    for e in evidence:
        found = TF.locate(e["quote"], paras[e["para_id"]]) if e["para_id"] in paras else None
        if not found:
            continue
        q = re.sub(r"\s+", " ", TF.widen(found, paras[e["para_id"]])).strip()
        if len(q) > T.QUOTE_MAX_CHARS or any(o["span_id"] == e["para_id"] and (q in o["quote"] or o["quote"] in q) for o in out):
            continue
        out.append({"span_id": e["para_id"], "quote": q})
    return out


def options(row: dict, repo: Path, raw: Path, panel: dict | None, cache: dict) -> list[tuple[str, list[dict]]]:
    """취약 행에 쓸 수 있는 (사유, 인용) 후보를 우선순위대로."""
    case, code = row["case_id"], row["attribute"]
    items = []
    if panel:
        for who in ("C", "A", "B"):
            it = cache.setdefault((who, case), jload(raw / who / f"train_{case}.json"))["items"].get(code)
            if it and it["decision"] == "weak":
                items.append(it)
    else:
        for m in MODELS:
            if row["votes"][m] == "weak":
                d = cache.setdefault((m, case), jload(repo / f"models/{m}/cases/{case}/s3b_attributes.verified.json"))
                items += [v for v in d["attributes"] if v["attribute"] == code]
    return [(clean_reason(i["reason"]), i["evidence"]) for i in items]


def choose_split(n: Counter, weak: Counter) -> tuple[int, dict[str, list[str]]]:
    block = {c: "+".join(b) for b in LINKED for c in b}
    names = sorted({block.get(c, c) for c in n})
    target = sum(weak.values()) / sum(n.values())
    for seed in range(1000):
        plan = {k: sorted(c for b in v for c in b.split("+")) for k, v in split_groups(names, RATIOS, seed).items()}
        rate = sum(weak[c] for c in plan["valid"]) / sum(n[c] for c in plan["valid"])
        if abs(rate - target) <= TOL:
            return seed, plan
    raise SystemExit("조건에 맞는 분할이 없음")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("--repo", "--track_f", "--out_dir"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    repo, tf, out_dir = Path(a.repo).expanduser(), Path(a.track_f).expanduser(), Path(a.out_dir)
    matrix = jload(repo / "gold/consensus/three_ai_matrix.json")["rows"]
    panel = {(x["case_id"], x["attribute"]): x for x in map(json.loads, (tf / "trackF_labels.jsonl").read_text(encoding="utf-8").splitlines())}
    assert len(matrix) == 1520 and len(panel) == 124 and all(re.fullmatch(r"ROOT-0\d\d", r["case_id"]) for r in matrix)

    labels, n, weak, skipped, ruled = {}, Counter(), Counter(), 0, 0
    for r in matrix:
        key = r["case_id"], r["attribute"]
        p = panel.get(key)
        rule = not p and not r["final_status"].startswith("CONFIRMED")
        if rule and r["principle"] not in RULE_NOT_WEAK:
            skipped += 1
            continue
        assert not rule or "weak" not in r["votes"].values(), key
        ruled += rule
        labels[key] = r, p, (p["vulnerable"] if p else r["final_status"] == "CONFIRMED_WEAK")
        n[key[0]] += 1
        weak[key[0]] += labels[key][2]
    assert (skipped, ruled, len(labels)) == (207, 228, 1313), (skipped, ruled, len(labels))

    seed, plan = choose_split(n, weak)
    side = {c: k for k, v in plan.items() for c in v}
    tax, cache, rows, dropped = T.load_taxonomy(), {}, {"train": [], "valid": []}, []
    for case in sorted(n):
        paras = T.drop_leaky(T.load_paragraphs(repo / "data/preprocessed", case))
        text = {p["para_id"]: unicodedata.normalize("NFC", p["text"]) for p in paras}
        idx, case_labels = T.BM25Index(paras), {}
        for attr in tax:
            if (case, attr["code"]) not in labels:
                continue
            r, p, vuln = labels[case, attr["code"]]
            lab = {"vulnerable": vuln, "rationale": "", "evidence": [], "source": "ai_panel" if p else "ai_consensus",
                   "generator": p["generator"] if p else "+".join(m for m in MODELS if r["votes"][m] == ("weak" if vuln else "not_weak"))}
            if not p and not r["final_status"].startswith("CONFIRMED"):
                lab.update(source="user_rule", generator="WE·RC: 세 AI 취약 0표")
            if vuln:
                opts = [(why, quotes(ev, text)) for why, ev in options(r, repo, tf / "raw", p, cache)]
                opts = [(why, q) for why, q in opts if why and q]
                ids = {s["para_id"] for s in idx.excerpt(T.attribute_query(attr))[1]}
                inside = [(why, [e for e in q if e["span_id"] in ids]) for why, q in opts]
                inside = [(why, q) for why, q in inside if q]
                if side[case] == "train":
                    if not inside:
                        dropped.append((case, attr["code"], "발췌에 근거 없음" if opts else "쓸 사유 없음"))
                        continue
                    why, q = inside[0]
                elif opts:
                    why, q = opts[0]
                else:  # 트랙 F에서 검수자 셋이 모두 보류였던 행: 조정자의 정답을 그대로 쓴다
                    why, q = p["rationale"], quotes([{"para_id": e["span_id"], "quote": e["quote"]} for e in p["evidence"]], text)
                lab.update(rationale=why, evidence=q[:T.EVIDENCE_MAX])
            case_labels[attr["code"]] = lab
        for row in T.build_case_rows(case, paras, tax, case_labels):
            if row["messages"][-1]["role"] != "assistant":
                continue
            if side[case] == "train":
                row["meta"].pop("spans")  # 채점에만 쓰는 본문 사본
            rows[side[case]].append(row)

    for name, rs in rows.items():
        errs = validate(rs)
        assert not errs, errs[:3]
        if name == "train":
            bad = [r["id"] for r in rs if T.format_errors(r["messages"][-1]["content"], r["meta"]["excerpt_ids"])]
            assert not bad, f"train 정답이 G0 형식을 어김: {bad[:5]}"
        write_jsonl(out_dir / f"{name}.jsonl", rs)
        w = sum(json.loads(r["messages"][-1]["content"])["vulnerable"] for r in rs)
        print(f"{name}: 사건 {len(plan[name])} 행 {len(rs)} 취약 {w} ({w / len(rs):.1%})", dict(Counter(r["meta"]["source"] for r in rs)))
    (out_dir / "splits.json").write_text(json.dumps(
        {"seed": seed, "ratios": RATIOS, "tolerance": TOL, "linked": LINKED, "groups": plan,
         "unreviewed_excluded": skipped, "we_rc_rule_not_weak": ruled, "train_dropped": dropped}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("seed", seed, "valid", plan["valid"], "| train에서 뺀 취약 행", len(dropped), dict(Counter(d[2] for d in dropped)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
