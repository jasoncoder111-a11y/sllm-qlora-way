"""추론: 베이스(+선택 어댑터)로 eval JSONL의 정답 자리를 생성해 predictions JSONL로 저장한다.
채점은 하지 않는다(채점은 로컬에서 sqw.score로). 끊기면 다시 실행해 이미 만든 id는 건너뛴다.
긴 입력부터 처리한다. 메모리가 모자라면 첫 행에서 바로 드러난다. 요약은 run 폴더 status.json의 predict.<split>에 남긴다.

  python -m sqw.predict --config <run.yaml> --split test --adapter <run_dir>/adapter --out <run_dir>/predictions/test.jsonl
  어댑터 없이 실행하면 베이스라인(학습 전) 예측.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch

from .config import load_config, resolve
from .data import read_jsonl
from . import models, runstate
from .train import render


def read_done(out: Path) -> list[dict]:
    """이미 만든 예측. 저장 중 끊겨 깨진 줄은 파일에서 지워 다시 만들게 한다."""
    if not out.exists():
        return []
    lines = [l for l in out.read_text(encoding="utf-8", errors="replace").split("\n") if l.strip()]
    recs = []
    for l in lines:
        try:
            recs.append(json.loads(l))
        except json.JSONDecodeError:
            print("깨진 줄을 지우고 다시 만듭니다")
    if len(recs) < len(lines):
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    return recs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--split", default="test", help="config data의 키(test, valid, serve 등)")
    ap.add_argument("--adapter", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--project_root", default=None)
    ap.add_argument("--max_new_tokens", type=int, default=None)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)

    cfg = load_config(a.config)
    root = Path(a.project_root) if a.project_root else Path(a.config).resolve().parent.parent
    rows = read_jsonl(resolve(cfg, a.split, root))
    if a.limit:
        rows = rows[: a.limit]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs = read_done(out)
    done = {r["id"] for r in recs}
    todo = sorted((r for r in rows if r["id"] not in done), key=lambda r: -sum(len(m["content"]) for m in r["messages"][:-1]))
    print(f"{len(done)}건 완료, {len(todo)}건 남음")
    if not todo:
        return 0

    model, _ = models.load_base(cfg)
    tok = models.load_tokenizer(cfg)
    if a.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, a.adapter)
    model.eval()
    gen = cfg.get("generate", {})
    max_new = a.max_new_tokens or gen.get("max_new_tokens", 256)
    ck = models.chat_kwargs(cfg)

    with out.open("a", encoding="utf-8") as f:
        for i, r in enumerate(todo, 1):
            prompt = render(tok, r["messages"][:-1], add_generation_prompt=True, **ck)
            ids = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
            t0 = time.time()
            with torch.no_grad():
                o = model.generate(**ids, max_new_tokens=max_new, do_sample=False,
                                   pad_token_id=tok.pad_token_id or tok.eos_token_id)
            text = tok.decode(o[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)
            rec = {"id": r["id"], "group": r.get("group"), "prediction": text,
                   "reference": r["messages"][-1]["content"], "sec": round(time.time() - t0, 2),
                   "prompt_tokens": int(ids["input_ids"].shape[1]),
                   "new_tokens": int(o.shape[1] - ids["input_ids"].shape[1])}
            if r.get("meta"):  # 유형별 집계용(category, difficulty, edge_case 등). sqw.score --by
                rec["meta"] = r["meta"]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            recs.append(rec)
            if i == 1 or i % 10 == 0 or i == len(todo):
                mean = sum(x["sec"] for x in recs[-i:]) / i
                gb = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0
                print(f"{i}/{len(todo)} 입력 {rec['prompt_tokens']}토큰 {rec['sec']}초 | 평균 {mean:.1f}초 "
                      f"남은 시간 약 {mean * (len(todo) - i) / 60:.0f}분 | 최대 메모리 {gb:.1f}GB", flush=True)
    run_dir = out.parent.parent
    summary = {"n": len(recs), "rows": len(rows), "sec_mean": round(sum(x["sec"] for x in recs) / len(recs), 2),
               "hit_max_new_tokens": sum(x["new_tokens"] >= max_new for x in recs), "max_new_tokens": max_new,
               "peak_mem_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2) if torch.cuda.is_available() else None}
    runstate.write_status(run_dir, predict={**runstate.read_status(run_dir).get("predict", {}), a.split: summary})
    print("완료:", out, summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
