"""학습 데이터(JSONL) 형식 검증과 통계.

한 줄 = 한 예제:
  {"id": "...", "group": "...", "messages": [{"role": "system|user|assistant", "content": "..."}, ...]}
- 마지막 메시지는 assistant(정답)여야 한다. 손실은 마지막 assistant 내용에만 건다.
- group: 같은 원천(문서·사건·고객 등)에서 나온 예제 묶음. 분할과 누수 검사의 단위.
- meta (선택, dict): 평가 예제는 category·difficulty·edge_case를 둔다(`sqw.score --by category`).
  정답 출처는 source="ai_draft"|"ai_consensus"|"human", generator="<모델 이름 또는 표>"(약관 확인용, 교재 p.163).
- 프롬프트는 바뀌지 않는 지침을 앞(system)에, 바뀌는 발췌·질문을 뒤(user)에 둔다(prefix caching, 교재 p.250).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROLES = {"system", "user", "assistant"}


def read_jsonl(path: str | Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{n}: JSON 오류: {e}") from e
    return rows


def write_jsonl(path: str | Path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def validate(rows: list[dict]) -> list[str]:
    """오류 메시지 목록을 돌려준다. 비어 있으면 통과."""
    errs, seen = [], set()
    for i, r in enumerate(rows):
        tag = f"[{i}] id={r.get('id')!r}"
        if "id" not in r:
            errs.append(f"{tag}: id 없음")
        elif r["id"] in seen:
            errs.append(f"{tag}: id 중복")
        seen.add(r.get("id"))
        if not r.get("group"):
            errs.append(f"{tag}: group 없음")
        if "meta" in r and not isinstance(r["meta"], dict):
            errs.append(f"{tag}: meta는 dict여야 함")
        msgs = r.get("messages")
        if not isinstance(msgs, list) or len(msgs) < 2:
            errs.append(f"{tag}: messages는 2개 이상인 목록이어야 함")
            continue
        for m in msgs:
            if m.get("role") not in ROLES or not isinstance(m.get("content"), str):
                errs.append(f"{tag}: 잘못된 메시지 {str(m)[:60]}")
        if msgs[-1].get("role") != "assistant":
            errs.append(f"{tag}: 마지막 메시지가 assistant가 아님")
        if not str(msgs[-1].get("content", "")).strip():
            errs.append(f"{tag}: 정답(assistant) 내용이 비어 있음")
    return errs


def stats(rows: list[dict], tokenizer=None) -> dict:
    def length(r):
        text = "\n".join(m["content"] for m in r["messages"])
        return len(tokenizer(text)["input_ids"]) if tokenizer else len(text)

    lens = [length(r) for r in rows] or [0]
    q = statistics.quantiles(lens, n=20) if len(lens) >= 2 else [lens[0]] * 19
    return {
        "n": len(rows),
        "groups": len({r.get("group") for r in rows}),
        "unit": "tokens" if tokenizer else "chars",
        "len_mean": round(statistics.mean(lens), 1),
        "len_p50": q[9],
        "len_p95": q[18],
        "len_max": max(lens),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="JSONL 데이터 검증·통계")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--tokenizer", help="HF 토크나이저 이름(선택, 토큰 길이 통계)")
    a = ap.parse_args(argv)
    tok = None
    if a.tokenizer:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(a.tokenizer)
    bad = 0
    for f in a.files:
        rows = read_jsonl(f)
        errs = validate(rows)
        print(json.dumps({"file": f, "errors": len(errs), **stats(rows, tok)}, ensure_ascii=False))
        for e in errs[:20]:
            print("  ", e)
        bad += bool(errs)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
