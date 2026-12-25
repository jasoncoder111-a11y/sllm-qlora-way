"""판정 확률 추론: 정답 JSON의 판정 자리에서 "양성/음성" 토큰 확률을 재고, 양성 쪽 답을 생성해 둔다.
문턱값은 여기서 정하지 않는다. 로컬에서 valid로 고른다(예: projects/<p>/eval/threshold.py).

run 설정의 decision 블록:
  decision:
    prefix: '{"vulnerable":'        # 모델 답이 늘 이렇게 시작한다(학습 정답 형식)
    positive: ' true'                # prefix 바로 뒤 토큰 하나여야 한다
    negative: ' false'
    negative_output: '{"vulnerable": false, "rationale": "", "evidence": []}'  # 음성일 때 답(고정). 비우면 음성도 생성
    gen_min: 0.02                    # 양성 확률이 이 값 이상인 행만 양성 답을 생성(문턱값은 이 아래로 못 내림)

1단계: 모든 행에 대해 프롬프트+prefix를 한 번 통과시켜 p_pos = P(positive) / (P(positive)+P(negative))를 잰다.
       → <out_dir>/<split>_prob.jsonl
2단계: p_pos 높은 순으로 prefix+positive를 강제로 붙이고 나머지를 생성한다.
       → <out_dir>/<split>_pos.jsonl
둘 다 끊기면 다시 실행해 이어간다. 높은 순으로 만들므로 중간에 멈춰도 "p_pos ≥ p_cut 행은 모두 생성됨"이 성립하고,
status.json의 predict_prob.<split>.p_cut에 남는다.

  python -m sqw.predict_prob --config <run.yaml> --split valid --adapter <dir>/adapter --out_dir <run_dir>/predictions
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
from .predict import read_done
from .train import render


def choice_ids(tok, prefix: str, positive: str, negative: str) -> tuple[int, int]:
    """prefix 바로 뒤에 오는 양성·음성 토큰 id. 토큰 하나가 아니면 이 방식은 쓸 수 없다."""
    base = tok(prefix, add_special_tokens=False)["input_ids"]
    out = []
    for c in (positive, negative):
        ids = tok(prefix + c, add_special_tokens=False)["input_ids"]
        if ids[: len(base)] != base or len(ids) != len(base) + 1:
            raise ValueError(f"{c!r}가 prefix 뒤 토큰 하나로 나뉘지 않음: {ids[len(base):]}")
        out.append(ids[-1])
    return out[0], out[1]


def last_logits(model, ids) -> torch.Tensor:
    """마지막 위치 logits만. 전체 길이 × 어휘 크기 logits는 T4 메모리를 넘는다."""
    try:
        return model(**ids, logits_to_keep=1).logits[0, -1].float()
    except TypeError:
        return model(**ids, num_logits_to_keep=1).logits[0, -1].float()


def p_cut(probs: dict[str, float], generated: set[str], gen_min: float) -> float | None:
    """p_pos ≥ 이 값인 행은 모두 양성 답이 있다. 생성 대상(gen_min 이상)이 다 있으면 gen_min."""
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
    ap.add_argument("--config", required=True)
    ap.add_argument("--split", default="valid")
    ap.add_argument("--adapter", default=None)
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--project_root", default=None)
    ap.add_argument("--max_new_tokens", type=int, default=None)
    ap.add_argument("--time_budget_min", type=float, default=0, help="0이면 제한 없음. 넘으면 2단계를 멈춤")
    ap.add_argument("--gen_min", type=float, default=None,
                    help="decision.gen_min 대신. test처럼 문턱값이 이미 정해졌으면 그 값을 주어 필요한 행만 생성")
    a = ap.parse_args(argv)
    started = time.time()

    cfg = load_config(a.config)
    dec = cfg.get("decision") or {}
    for k in ("prefix", "positive", "negative"):
        if not dec.get(k):
            raise SystemExit(f"run 설정에 decision.{k}가 없습니다")
    gen_min = float(a.gen_min if a.gen_min is not None else dec.get("gen_min", 0.02))
    neg_out = dec.get("negative_output")
    if not neg_out:
        raise SystemExit("decision.negative_output이 없습니다(음성 답 생성은 아직 지원하지 않음)")

    root = Path(a.project_root) if a.project_root else Path(a.config).resolve().parent.parent
    rows = {r["id"]: r for r in read_jsonl(resolve(cfg, a.split, root))}
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    f_prob, f_pos = out_dir / f"{a.split}_prob.jsonl", out_dir / f"{a.split}_pos.jsonl"
    probs = {r["id"]: r["p_pos"] for r in read_done(f_prob)}
    gen = {r["id"] for r in read_done(f_pos)}
    todo1 = [i for i in rows if i not in probs]
    print(f"1단계 {len(probs)}건 완료, {len(todo1)}건 남음")

    tok = models.load_tokenizer(cfg)
    pos_id, neg_id = choice_ids(tok, dec["prefix"], dec["positive"], dec["negative"])
    model, _ = models.load_base(cfg)
    if a.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, a.adapter)
    model.eval()
    ck = models.chat_kwargs(cfg)
    max_new = a.max_new_tokens or cfg.get("generate", {}).get("max_new_tokens", 256)

    def prompt_of(r):
        return render(tok, r["messages"][:-1], add_generation_prompt=True, **ck)

    with f_prob.open("a", encoding="utf-8") as f:
        for n, i in enumerate(todo1, 1):
            r = rows[i]
            ids = tok(prompt_of(r) + dec["prefix"], return_tensors="pt", add_special_tokens=False).to(model.device)
            t0 = time.time()
            with torch.no_grad():
                lp = torch.log_softmax(last_logits(model, ids), -1)
            two = torch.softmax(torch.stack([lp[pos_id], lp[neg_id]]), -1)
            rec = {"id": i, "group": r.get("group"), "p_pos": round(float(two[0]), 6),
                   "mass": round(float(lp[pos_id].exp() + lp[neg_id].exp()), 6),  # 두 토큰이 차지한 확률(1에 가까워야 함)
                   "reference": r["messages"][-1]["content"], "prompt_tokens": int(ids["input_ids"].shape[1]),
                   "sec": round(time.time() - t0, 2)}
            if r.get("meta"):
                rec["meta"] = r["meta"]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            probs[i] = rec["p_pos"]
            if n == 1 or n % 20 == 0 or n == len(todo1):
                print(f"1단계 {n}/{len(todo1)} p={rec['p_pos']:.3f} {rec['sec']}초", flush=True)

    todo2 = sorted((i for i in rows if i not in gen and probs[i] >= gen_min), key=lambda i: -probs[i])
    print(f"2단계: 양성 확률 {gen_min} 이상 {sum(p >= gen_min for p in probs.values())}행 중 {len(gen)}건 완료, {len(todo2)}건 남음")
    stopped = False
    forced = dec["prefix"] + dec["positive"]
    with f_pos.open("a", encoding="utf-8") as f:
        for n, i in enumerate(todo2, 1):
            if a.time_budget_min and (time.time() - started) / 60 > a.time_budget_min:
                print("시간 예산 초과: 2단계를 멈춥니다. 다시 실행하면 이어갑니다")
                stopped = True
                break
            ids = tok(prompt_of(rows[i]) + forced, return_tensors="pt", add_special_tokens=False).to(model.device)
            t0 = time.time()
            with torch.no_grad():
                o = model.generate(**ids, max_new_tokens=max_new, do_sample=False,
                                   pad_token_id=tok.pad_token_id or tok.eos_token_id)
            text = forced + tok.decode(o[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)
            rec = {"id": i, "p_pos": probs[i], "prediction": text, "sec": round(time.time() - t0, 2),
                   "new_tokens": int(o.shape[1] - ids["input_ids"].shape[1])}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            gen.add(i)
            if n == 1 or n % 10 == 0 or n == len(todo2):
                print(f"2단계 {n}/{len(todo2)} p={probs[i]:.3f} {rec['sec']}초 {rec['new_tokens']}토큰", flush=True)

    cut = p_cut(probs, gen, gen_min)
    summary = {"rows": len(rows), "n_prob": len(probs), "n_pos_generated": len(gen), "gen_min": gen_min,
               "p_cut": cut, "complete": len(probs) == len(rows) and cut == gen_min and not stopped,
               "max_new_tokens": max_new, "negative_output": neg_out,
               "peak_mem_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2) if torch.cuda.is_available() else None}
    run_dir = out_dir.parent
    runstate.write_status(run_dir, predict_prob={**runstate.read_status(run_dir).get("predict_prob", {}), a.split: summary})
    print("완료:" if summary["complete"] else "중간 저장:", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
