"""Prepare S5b blind audit input with original reason and cause rationales stripped."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List

from common import (
    DATA_PREPROCESSED_DIR,
    MODELS_DIR,
    PROMPTS_DIR,
    SCHEMAS_DIR,
    dump_json,
    load_json,
    load_paragraphs,
    load_taxonomy,
)


def build_s5b_blind_input(
    case_id: str,
    model_dir: Path,
    preprocessed_root: Path = DATA_PREPROCESSED_DIR,
) -> Dict[str, Any]:
    """Select weak, insufficient, and low-confidence not_weak rows without exposing reason."""
    s3b_path = model_dir / "s3b_attributes.verified.json"
    s3b = load_json(s3b_path)
    paras = load_paragraphs(case_id, preprocessed_root)
    _, _, attr_meta = load_taxonomy()

    items: List[Dict[str, Any]] = []
    for row in s3b["attributes"]:
        dec = row["decision"]
        conf = row["confidence"]
        if dec in ("weak", "insufficient") or (dec == "not_weak" and conf == "low"):
            code = row["attribute"]
            meta = attr_meta[code]
            ev_with_context: List[Dict[str, Any]] = []
            for ev in row.get("evidence", []):
                pid = ev["para_id"]
                p_row = paras.get(pid, {})
                ev_with_context.append({
                    "para_id": pid,
                    "header": p_row.get("header", ""),
                    "quote": ev["quote"],
                    "paragraph_text": p_row.get("text", ""),
                })
            cev_list = [
                {
                    "para_id": cev["para_id"],
                    "header": paras.get(cev["para_id"], {}).get("header", ""),
                    "quote": cev["quote"],
                    "paragraph_text": paras.get(cev["para_id"], {}).get("text", ""),
                }
                for cev in row.get("counter_evidence", [])
            ]
            # Notice: 'reason', 'cause_ids', 's3a' are strictly omitted so S5b cannot be persuaded.
            items.append({
                "attribute": code,
                "attribute_name": meta["name"],
                "attribute_definition": meta["definition"],
                "principle": meta["principle"],
                "decision": dec,
                "basis": row["basis"],
                "evidence_level": row["evidence_level"],
                "confidence": conf,
                "evidence": ev_with_context,
                "counter_evidence": cev_list,
            })

    payload = {
        "case_id": case_id,
        "model": s3b["model"],
        "blind_policy": "original reason and cause_ids intentionally stripped",
        "item_count": len(items),
        "items": items,
    }
    dump_json(model_dir / "s5b_blind_input.json", payload)
    return payload


def write_handoff(model_dir: Path, payload: Dict[str, Any]) -> Path:
    """Render a portable audit request from canonical prompt/schema and blind input."""
    import json

    schema = load_json(SCHEMAS_DIR / "s5_verify.schema.json")
    audit_schema = schema["properties"]["s5b_blind_audit"]
    prompt = (PROMPTS_DIR / "S5b_audit.md").read_text(encoding="utf-8")
    text = (
        f"# {payload['case_id']} 독립 블라인드 감사 요청\n\n"
        f"작성 트랙: {payload['model']}\n\n"
        + prompt
        + "\n## 출력 스키마 (정본 s5_verify.schema.json에서 생성)\n\n```json\n"
        + json.dumps(audit_schema, ensure_ascii=False, indent=2)
        + "\n```\n\n## 블라인드 입력\n\n```json\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n```\n"
    )
    path = model_dir / "s5b_handoff.md"
    path.write_text(text, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare blind S5b audit payload without original reason.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--model", default="gemini", choices=["gemini", "claude", "chatgpt"])
    parser.add_argument("--handoff", action="store_true", help="Also render portable reviewer instructions, schema and blind input.")
    args = parser.parse_args()

    model_dir = MODELS_DIR / args.model / "cases" / args.case
    out = build_s5b_blind_input(args.case, model_dir)
    print(f"Prepared S5b blind input for {args.case}: {out['item_count']} items")
    if args.handoff:
        print(f"Handoff: {write_handoff(model_dir, out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
