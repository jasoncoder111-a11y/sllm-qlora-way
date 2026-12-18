"""추론: 베이스(+선택 어댑터)로 eval JSONL의 정답 자리를 생성해 predictions JSONL로 저장한다.
채점은 하지 않는다(채점은 로컬에서 sqw.score로). 끊기면 다시 실행해 이미 만든 id는 건너뛴다.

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
from .train import compute_dtype, render


def main(argv=None) -> int:
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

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
    done = {json.loads(l)["id"] for l in out.open(encoding="utf-8")} if out.exists() else set()
    todo = [r for r in rows if r["id"] not in done]
    print(f"{len(done)}건 완료, {len(todo)}건 남음")
    if not todo:
        return 0

    trc = cfg.get("trust_remote_code", False)
    tok = AutoTokenizer.from_pretrained(a.adapter or cfg["base_model"], trust_remote_code=trc)
    kw = {"dtype": compute_dtype()}
    if cfg.get("quant", {}).get("load_in_4bit", True) and torch.cuda.is_available():
        kw["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=compute_dtype())
        kw["device_map"] = {"": 0}
    model = AutoModelForCausalLM.from_pretrained(cfg["base_model"], trust_remote_code=trc, **kw)
    if a.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, a.adapter)
    model.eval()
    gen = cfg.get("generate", {})
    max_new = a.max_new_tokens or gen.get("max_new_tokens", 256)

    with out.open("a", encoding="utf-8") as f:
        for r in todo:
            prompt = render(tok, r["messages"][:-1], add_generation_prompt=True)
            ids = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
            t0 = time.time()
            with torch.no_grad():
                o = model.generate(**ids, max_new_tokens=max_new, do_sample=False,
                                   pad_token_id=tok.pad_token_id or tok.eos_token_id)
            text = tok.decode(o[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)
            f.write(json.dumps({"id": r["id"], "group": r.get("group"), "prediction": text,
                                "reference": r["messages"][-1]["content"],
                                "sec": round(time.time() - t0, 2)}, ensure_ascii=False) + "\n")
            f.flush()
    print("완료:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
