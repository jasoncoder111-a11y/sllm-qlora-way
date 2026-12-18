"""평가셋(test·serve 등) JSONL 만들기. 사건 × 속성 1행.

  python projects/sllm-qlora-way/eval/build_eval.py \
      --labels labels_test15.jsonl --paragraphs <S0 data/preprocessed> \
      --mode serve --out <Drive>/sqw/sllm-qlora-way/data/test.jsonl

입력
- --paragraphs: 사건별 `<case_id>/paragraphs.jsonl` (파일럿 S0 출력: para_id, header, text, pdf_page)
- --labels: 확정 정답 JSONL. 한 줄 = 사건 1건 × 속성 1개
    {"case_id": "ROOT-101", "attribute": "PA1", "vulnerable": true | false | null,
     "rationale": "...", "evidence": [{"span_id": "ROOT-101-p010-03", "quote": "..."}],
     "source": "ai_consensus" | "human", "generator": "3ai:claude,gemini,codex"}
  vulnerable=null(근거 부족·검증 실패 마스크)은 평가에서 뺀다.
  evidence가 3개를 넘으면 앞의 3개만 정답에 쓴다(출력 형식 1~3개에 맞춤, stats.evidence_trimmed에 개수 기록).
- --mode serve: BM25 발췌만(서빙 조건, 주지표). oracle: 정답 근거 문단을 앞에 넣음(참고 지표).

출력 행: sqw 데이터 형식(id, group=case_id, messages, meta). meta.spans는 채점기의 인용 확인용 발췌 원문이다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from excerpt import TA_SYSTEM, build_prompt, estimate_tokens, normalize_for_match  # noqa: E402

HERE = Path(__file__).resolve().parent


def load_taxonomy(path: Path = HERE / "taxonomy.json") -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for p in data["principles"]:
        for a in p["attributes"]:
            out[a["code"]] = {**a, "principle": p["code"]}
    return out


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def check_label(lab: dict, paras_by_id: dict[str, dict]) -> list[str]:
    """정답 자체의 형식 검사. 정답 인용이 원문에 없으면 정답이 틀린 것이다."""
    errs, v, ev = [], lab.get("vulnerable"), lab.get("evidence") or []
    key = f"{lab.get('case_id')}-{lab.get('attribute')}"
    if v is True:
        if not (lab.get("rationale") or "").strip():
            errs.append(f"{key}: true인데 rationale 없음")
        if not ev:
            errs.append(f"{key}: true인데 evidence 없음")
    elif v is False and ev:
        errs.append(f"{key}: false인데 evidence 있음")
    for e in ev:
        p = paras_by_id.get(e.get("span_id"))
        if p is None:
            errs.append(f"{key}: span_id {e.get('span_id')} 없음")
        elif normalize_for_match(e.get("quote", "")) not in normalize_for_match(p["text"]):
            errs.append(f"{key}: 인용이 {e['span_id']} 원문에 없음")
        elif len(e.get("quote", "")) > 200:
            errs.append(f"{key}: 인용 200자 초과")
    if lab.get("source") not in ("ai_consensus", "human"):
        errs.append(f"{key}: source는 ai_consensus 또는 human")
    return errs


def build(labels: list[dict], para_root: Path, mode: str, taxonomy: dict[str, dict]) -> tuple[list[dict], dict]:
    rows, errs, masked, trimmed = [], [], 0, 0
    cache: dict[str, list[dict]] = {}
    seen = set()
    for lab in labels:
        cid, code = lab["case_id"], lab["attribute"]
        if (cid, code) in seen:
            errs.append(f"{cid}-{code}: 중복")
            continue
        seen.add((cid, code))
        if code not in taxonomy:
            errs.append(f"{cid}-{code}: 모르는 속성")
            continue
        if cid not in cache:
            cache[cid] = read_jsonl(para_root / cid / "paragraphs.jsonl")
        paras = cache[cid]
        if lab.get("vulnerable") is None:
            masked += 1
            continue
        e = check_label(lab, {p["para_id"]: p for p in paras})
        if e:
            errs.extend(e)
            continue
        attr = taxonomy[code]
        ev = lab.get("evidence") or []
        if len(ev) > 3:
            ev, trimmed = ev[:3], trimmed + 1
        gold_ids = [x["span_id"] for x in ev]
        user, excerpt, _ = build_prompt(cid, attr, paras, mode=mode, gold_span_ids=gold_ids)
        ex_ids = {p["para_id"] for p in excerpt}
        target = {"vulnerable": lab["vulnerable"], "rationale": lab.get("rationale") or "",
                  "evidence": [{"span_id": x["span_id"], "quote": x["quote"]} for x in ev]}
        rows.append({
            "id": f"TA-{cid}-{code}",
            "group": cid,
            "messages": [{"role": "system", "content": TA_SYSTEM},
                         {"role": "user", "content": user},
                         {"role": "assistant", "content": json.dumps(target, ensure_ascii=False)}],
            "meta": {
                "category": attr["principle"], "attribute": code, "mode": mode,
                "source": lab["source"], "generator": lab.get("generator", ""),
                "gold_in_excerpt": all(g in ex_ids for g in gold_ids) if gold_ids else None,
                "prompt_tokens_est": estimate_tokens(TA_SYSTEM) + estimate_tokens(user),
                "spans": {p["para_id"]: p["text"] for p in excerpt},
            },
        })
    pos = [r for r in rows if json.loads(r["messages"][-1]["content"])["vulnerable"]]
    hit = [r for r in pos if r["meta"]["gold_in_excerpt"]]
    stats = {
        "mode": mode, "n": len(rows), "cases": len(cache), "positives": len(pos), "masked": masked, "evidence_trimmed": trimmed,
        "by_source": dict(Counter(r["meta"]["source"] for r in rows)),
        "gold_in_excerpt_rate": round(len(hit) / len(pos), 4) if pos else None,
        "prompt_tokens_est_max": max((r["meta"]["prompt_tokens_est"] for r in rows), default=0),
        "errors": errs,
    }
    return rows, stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True, type=Path)
    ap.add_argument("--paragraphs", required=True, type=Path)
    ap.add_argument("--mode", choices=["serve", "oracle"], default="serve")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    rows, stats = build(read_jsonl(a.labels), a.paragraphs, a.mode, load_taxonomy())
    print(json.dumps({k: v for k, v in stats.items() if k != "errors"}, ensure_ascii=False))
    if stats["errors"]:
        print("\n".join(stats["errors"][:50]), file=sys.stderr)
        print(f"정답 오류 {len(stats['errors'])}건. 파일을 쓰지 않았다.", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
