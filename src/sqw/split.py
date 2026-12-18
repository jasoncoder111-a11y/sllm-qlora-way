"""group 단위 결정적 분할. 같은 group은 반드시 한 분할에만 들어간다."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .data import read_jsonl, write_jsonl


def _rank(group: str, seed: int) -> str:
    return hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()


def split_groups(groups: list[str], ratios: dict[str, float], seed: int = 0) -> dict[str, list[str]]:
    order = sorted(set(groups), key=lambda g: _rank(g, seed))
    total, out, start = len(order), {}, 0
    names = list(ratios)
    for i, name in enumerate(names):
        end = total if i == len(names) - 1 else start + round(total * ratios[name])
        out[name] = sorted(order[start:end])
        start = end
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="group 단위 train/valid/test 분할")
    ap.add_argument("input")
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--ratios", default="train=0.8,valid=0.1,test=0.1")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    ratios = {k: float(v) for k, v in (p.split("=") for p in a.ratios.split(","))}
    rows = read_jsonl(a.input)
    plan = split_groups([r["group"] for r in rows], ratios, a.seed)
    out = Path(a.out_dir)
    for name, gs in plan.items():
        gset = set(gs)
        write_jsonl(out / f"{name}.jsonl", [r for r in rows if r["group"] in gset])
    (out / "splits.json").write_text(
        json.dumps({"seed": a.seed, "ratios": ratios, "groups": plan}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print({k: len(v) for k, v in plan.items()}, "groups ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
