"""판정 확률 추론의 맥(MLX) 판: 배포 형태(mlx-lm 4bit + LoRA)로 sqw.predict_prob과 같은 파일을 만든다(G8 재평가).
결과 형식·이어하기·p_cut은 sqw.predict_prob과 같다. 판정 계산은 웹앱 MLX 서버(model_servers/gemma_mlx/server.py)와 같다:
마지막 위치만 float32로 투영하고 final_logit_softcapping을 적용한다.

  python -m sqw.predict_prob_mlx --config <run.yaml> --data <valid.jsonl> --model mlx-community/gemma-4-E4B-it-qat-4bit \
      --adapter <mlx_adapter_dir> --out_dir <dir> --split valid [--gen_min 0.112795]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path

from .config import load_config
from .data import read_jsonl


# sqw.predict·predict_prob은 torch를 불러오므로(맥 MLX 환경에는 없음) 같은 동작을 여기 둔다. 테스트가 둘이 같음을 확인한다.
def read_done(out: Path) -> list[dict]:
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


def p_cut(probs: dict[str, float], generated: set[str], gen_min: float) -> float | None:
    order = sorted(probs, key=lambda i: -probs[i])
    cut = None
    for i in order:
        if probs[i] < gen_min:
            return gen_min
        if i not in generated:
            return cut
        cut = probs[i]
    return gen_min if order else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="decision 블록이 있는 run 설정")
    ap.add_argument("--data", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--split", default="valid")
    ap.add_argument("--gen_min", type=float, default=None)
    ap.add_argument("--max_new_tokens", type=int, default=None)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import mlx.core as mx
    import mlx_lm
    from mlx_lm.sample_utils import make_sampler

    cfg = load_config(a.config)
    dec = cfg["decision"]
    gen_min = float(a.gen_min if a.gen_min is not None else dec.get("gen_min", 0.02))
    max_new = a.max_new_tokens or cfg.get("generate", {}).get("max_new_tokens", 768)
    rows = read_jsonl(a.data)
    if a.limit:
        rows = rows[: a.limit]
    rows = {r["id"]: r for r in rows}
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    f_prob, f_pos = out_dir / f"{a.split}_prob.jsonl", out_dir / f"{a.split}_pos.jsonl"
    probs = {r["id"]: r["p_pos"] for r in read_done(f_prob)}
    gen = {r["id"] for r in read_done(f_pos)}

    model, tok = mlx_lm.load(a.model, adapter_path=a.adapter)
    for t in ("<turn|>", "<eos>"):
        tok.add_eos_token(t)
    hf = getattr(tok, "_tokenizer", tok)
    lm = getattr(model, "language_model", model)
    project = lm.model.embed_tokens.as_linear if lm.tie_word_embeddings else lm.lm_head
    cap = getattr(lm, "final_logit_softcapping", None)
    pre = hf.encode(dec["prefix"], add_special_tokens=False)
    ids_pos = hf.encode(dec["prefix"] + dec["positive"], add_special_tokens=False)
    ids_neg = hf.encode(dec["prefix"] + dec["negative"], add_special_tokens=False)
    assert ids_pos[:-1] == pre == ids_neg[:-1], "판정 토큰이 prefix 뒤 한 토큰이 아님"
    pos_id, neg_id = ids_pos[-1], ids_neg[-1]

    def prompt_text(r):
        return hf.apply_chat_template(r["messages"][:-1], tokenize=False, add_generation_prompt=True)

    todo1 = [i for i in rows if i not in probs]
    print(f"1단계 {len(probs)}건 완료, {len(todo1)}건 남음", flush=True)
    with f_prob.open("a", encoding="utf-8") as f:
        for n, i in enumerate(todo1, 1):
            r = rows[i]
            ids = hf.encode(prompt_text(r) + dec["prefix"], add_special_tokens=False)
            t0 = time.time()
            h = lm.model(mx.array(ids)[None])[:, -1:, :]
            logits = project(h.astype(mx.float32))
            if cap is not None:
                logits = mx.tanh(logits / cap) * cap
            logits = logits[0, -1].astype(mx.float32)
            lp = logits - mx.logsumexp(logits)
            lt, lf = lp[pos_id].item(), lp[neg_id].item()
            mx.clear_cache()
            rec = {"id": i, "group": r.get("group"), "p_pos": round(1 / (1 + math.exp(min(700, lf - lt))), 6),
                   "mass": round(math.exp(lt) + math.exp(lf), 6), "reference": r["messages"][-1]["content"],
                   "prompt_tokens": len(ids), "sec": round(time.time() - t0, 2)}
            if r.get("meta"):
                rec["meta"] = r["meta"]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            probs[i] = rec["p_pos"]
            if n == 1 or n % 20 == 0 or n == len(todo1):
                print(f"1단계 {n}/{len(todo1)} p={rec['p_pos']:.3f} {rec['prompt_tokens']}토큰 {rec['sec']}초", flush=True)

    greedy = make_sampler(temp=0.0)
    forced = dec["prefix"] + dec["positive"]
    todo2 = sorted((i for i in rows if i not in gen and probs[i] >= gen_min), key=lambda i: -probs[i])
    print(f"2단계: {gen_min} 이상 {sum(p >= gen_min for p in probs.values())}행 중 {len(gen)}건 완료, {len(todo2)}건 남음", flush=True)
    with f_pos.open("a", encoding="utf-8") as f:
        for n, i in enumerate(todo2, 1):
            t0 = time.time()
            text = mlx_lm.generate(model, tok, prompt=prompt_text(rows[i]) + forced, max_tokens=max_new,
                                   sampler=greedy, verbose=False)
            mx.clear_cache()
            rec = {"id": i, "p_pos": probs[i], "prediction": forced + text, "sec": round(time.time() - t0, 2),
                   "new_tokens": len(hf.encode(text, add_special_tokens=False))}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            gen.add(i)
            if n == 1 or n % 10 == 0 or n == len(todo2):
                print(f"2단계 {n}/{len(todo2)} p={probs[i]:.3f} {rec['sec']}초", flush=True)

    summary = {"rows": len(rows), "n_prob": len(probs), "n_pos_generated": len(gen), "gen_min": gen_min,
               "p_cut": p_cut(probs, gen, gen_min), "model": a.model, "adapter": a.adapter,
               "mlx_lm": mlx_lm.__version__, "mlx": mx.__version__,
               "peak_mem_gb": round(mx.get_peak_memory() / 2**30, 2) if hasattr(mx, "get_peak_memory") else None}
    (out_dir / f"{a.split}_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("완료:", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
