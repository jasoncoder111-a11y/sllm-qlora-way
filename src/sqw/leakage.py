"""분할 간 누수 검사: group 겹침, 입력 완전 중복, n-gram 근사 중복."""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata

from .data import read_jsonl


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower()
    return re.sub(r"\s+", " ", s).strip()


def prompt_text(r: dict) -> str:
    return _norm("\n".join(m["content"] for m in r["messages"][:-1] if m["role"] != "system"))


def _grams(s: str, n: int) -> set[str]:
    return {s[i : i + n] for i in range(max(1, len(s) - n + 1))}


def check(train: list[dict], test: list[dict], n: int = 13, threshold: float = 0.6) -> dict:
    tg = {r["group"] for r in train}
    group_overlap = sorted({r["group"] for r in test} & tg)
    texts = {prompt_text(r): r["id"] for r in train}
    exact = [(r["id"], texts[prompt_text(r)]) for r in test if prompt_text(r) in texts]
    train_grams = [(r["id"], _grams(prompt_text(r), n)) for r in train]
    # 공통 템플릿(지시문 등)에서 나온 n-gram은 근사 중복 판단에서 뺀다: train의 절반 이상에 나오는 것
    df: dict[str, int] = {}
    for _, g in train_grams:
        for x in g:
            df[x] = df.get(x, 0) + 1
    common = {x for x, c in df.items() if c > max(1, len(train) // 2)}
    train_grams = [(tid, g - common) for tid, g in train_grams]
    near = []
    for r in test:
        g = _grams(prompt_text(r), n) - common
        if not g:
            continue
        best = max(((len(g & tg_) / len(g), tid) for tid, tg_ in train_grams), default=(0.0, None))
        if best[0] >= threshold:
            near.append({"test_id": r["id"], "train_id": best[1], "containment": round(best[0], 3)})
    return {
        "group_overlap": group_overlap,
        "exact_dup": exact,
        "near_dup": near,
        "ok": not (group_overlap or exact or near),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="train ↔ eval 누수 검사")
    ap.add_argument("train")
    ap.add_argument("evals", nargs="+")
    ap.add_argument("--ngram", type=int, default=13)
    ap.add_argument("--threshold", type=float, default=0.6, help="test 입력 n-gram이 train 한 예제에 포함된 비율")
    a = ap.parse_args(argv)
    train = read_jsonl(a.train)
    ok = True
    for f in a.evals:
        res = check(train, read_jsonl(f), a.ngram, a.threshold)
        ok &= res["ok"]
        print(json.dumps({"eval": f, **res}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
