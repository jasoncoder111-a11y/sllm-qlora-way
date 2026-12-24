"""QLoRA 학습. Colab 무료(T4 15GB)에서 끊겨도 같은 명령을 다시 실행하면 마지막 체크포인트에서 이어간다.

  python -m sqw.train --config projects/<p>/runs/<run_id>.yaml --run_dir /content/drive/MyDrive/sqw/<p>/runs/<run_id>

- 손실은 마지막 assistant 메시지(정답) 토큰에만 건다. 출력 확률(logits)도 정답 구간에서만 계산한다
  (train.answer_only_logits, 기본 켬). Gemma 4는 어휘가 262,144라 6,700토큰 전체의 logits만 fp32로 약 7GB다.
- --time_budget_min: 이 시간이 지나면 체크포인트를 저장하고 깔끔히 멈춘다(세션 12시간 한도 대비).
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import torch
import yaml

from . import models, runstate
from .config import load_config, resolve
from .data import read_jsonl, validate


# ---------- 데이터 ----------

def render(tokenizer, messages: list[dict], add_generation_prompt: bool, **chat_kwargs) -> str:
    if getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=add_generation_prompt, **chat_kwargs
        )
    # 채팅 템플릿이 없는 토크나이저(테스트용) 대비 단순 형식
    s = "".join(f"<|{m['role']}|>\n{m['content']}\n" for m in messages)
    return s + ("<|assistant|>\n" if add_generation_prompt else "")


def encode(tokenizer, row: dict, max_len: int, chat_kwargs: dict | None = None) -> dict | None:
    """프롬프트(마지막 assistant 앞까지) 토큰은 label -100으로 가린다. 너무 길면 None."""
    ck = chat_kwargs or {}
    prompt = render(tokenizer, row["messages"][:-1], add_generation_prompt=True, **ck)
    full = render(tokenizer, row["messages"], add_generation_prompt=False, **ck)
    if not full.startswith(prompt):  # 템플릿이 접두 일관성을 깨는 경우: 정답만 이어 붙인다
        full = prompt + row["messages"][-1]["content"] + (tokenizer.eos_token or "")
    p_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    f_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    if tokenizer.eos_token_id is not None and (not f_ids or f_ids[-1] != tokenizer.eos_token_id):
        f_ids = f_ids + [tokenizer.eos_token_id]
    if len(f_ids) > max_len:
        return None
    labels = [-100] * len(p_ids) + f_ids[len(p_ids):]
    return {"input_ids": f_ids, "labels": labels}


class Collator:
    def __init__(self, pad_id: int):
        self.pad_id = pad_id

    def __call__(self, batch):
        n = max(len(b["input_ids"]) for b in batch)
        ids = torch.full((len(batch), n), self.pad_id, dtype=torch.long)
        lab = torch.full((len(batch), n), -100, dtype=torch.long)
        att = torch.zeros((len(batch), n), dtype=torch.long)
        for i, b in enumerate(batch):
            L = len(b["input_ids"])
            ids[i, :L] = torch.tensor(b["input_ids"])
            lab[i, :L] = torch.tensor(b["labels"])
            att[i, :L] = 1
        return {"input_ids": ids, "labels": lab, "attention_mask": att}


def oversample(rows: list[dict], spec: dict | None) -> list[dict]:
    """data.oversample {match: 정답에 들어 있는 문자열, factor: 정수}: 정답이 match를 포함하는 행을 factor번 넣는다.
    train에만 쓴다. 순서는 Trainer가 섞는다."""
    if not spec:
        return rows
    k = int(spec.get("factor", 1))
    if k < 1 or not spec.get("match"):
        raise SystemExit("data.oversample에는 match와 1 이상의 factor가 필요합니다")
    out = []
    for r in rows:
        out += [r] * (k if spec["match"] in r["messages"][-1]["content"] else 1)
    return out


def load_split(cfg, key, root, tokenizer):
    rows = read_jsonl(resolve(cfg, key, root))
    errs = validate(rows)
    if errs:
        raise SystemExit(f"{key} 데이터 오류 {len(errs)}건, 예: {errs[:3]}")
    if key == "train":
        n0 = len(rows)
        rows = oversample(rows, cfg["data"].get("oversample"))
        if len(rows) != n0:
            print(f"train 중복 넣기: {n0}행 → {len(rows)}행")
    ck = models.chat_kwargs(cfg)
    enc = [encode(tokenizer, r, cfg["data"]["max_seq_len"], ck) for r in rows]
    kept = [e for e in enc if e]
    return kept, len(rows) - len(kept)


# ---------- 모델 ----------

compute_dtype = models.compute_dtype


def load_model(cfg):
    from peft import LoraConfig, get_peft_model

    model, tok = models.load_base(cfg)
    t = cfg["train"]
    if t.get("gradient_checkpointing", True):
        # prepare_model_for_kbit_training은 임베딩을 fp32로 올려 T4에서 OOM을 낸 적이 있어(파일럿 I4) 쓰지 않는다.
        enable = getattr(model, "activation_checkpointing_enable", None) or model.gradient_checkpointing_enable
        try:
            enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        except TypeError:
            enable()
        model.enable_input_require_grads()
    model.config.use_cache = False
    lc = cfg["lora"]
    model = get_peft_model(
        model,
        LoraConfig(
            r=lc["r"],
            lora_alpha=lc["alpha"],
            lora_dropout=lc.get("dropout", 0.05),
            target_modules=models.lora_targets(cfg),
            task_type="CAUSAL_LM",
        ),
    )
    return model, tok


# ---------- 손실 ----------

def answer_window(labels: torch.Tensor) -> int:
    """정답 토큰을 예측하는 위치를 모두 덮는, 끝에서부터의 위치 수. 정답은 각 행의 끝쪽(오른쪽 패딩)에 있다."""
    n = labels.shape[1]
    has = labels.ne(-100)
    if not has.any():
        return 1
    first = has.float().argmax(dim=1)[has.any(dim=1)]
    return int(n - first.min().item() + 1)


def answer_only_loss(model, inputs: dict, num_items_in_batch=None):
    """logits_to_keep으로 정답 구간의 logits만 만든 뒤 교차 엔트로피. 전체 logits로 계산한 손실과 같다."""
    labels = inputs["labels"]
    keep = answer_window(labels)
    out = model(**{k: v for k, v in inputs.items() if k != "labels"}, logits_to_keep=keep, use_cache=False)
    logits = out.logits.float()
    n = labels.shape[1]
    target = torch.nn.functional.pad(labels[:, n - keep + 1:], (0, 1), value=-100).to(logits.device)
    total = torch.nn.functional.cross_entropy(logits.reshape(-1, logits.shape[-1]), target.reshape(-1),
                                              ignore_index=-100, reduction="sum")
    denom = num_items_in_batch if num_items_in_batch is not None else target.ne(-100).sum().clamp(min=1)
    if torch.is_tensor(denom):
        denom = denom.to(total.device)
    return total / denom, out


def trainer_class(answer_only: bool = True, in_order: bool = False):
    """answer_only면 정답 구간 logits만으로 손실을 낸다. in_order면 섞지 않고 데이터 순서대로 학습한다(스모크용)."""
    from torch.utils.data import SequentialSampler
    from transformers import Trainer

    class SqwTrainer(Trainer):
        def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
            if not answer_only:
                return super().compute_loss(model, inputs, return_outputs, num_items_in_batch)
            # 누적 배치 전체 정답 토큰 수로 나눴으면 Trainer가 다시 누적 횟수로 나누지 않게 한다
            self.loss_is_scaled_for_ga = num_items_in_batch is not None
            loss, out = answer_only_loss(model, inputs, num_items_in_batch)
            return (loss, out) if return_outputs else loss

        def _get_train_sampler(self, train_dataset=None):
            if in_order:
                return SequentialSampler(train_dataset if train_dataset is not None else self.train_dataset)
            return super()._get_train_sampler(train_dataset)

    return SqwTrainer


# ---------- 학습 ----------

def main(argv=None) -> int:
    from transformers import TrainerCallback, TrainingArguments, set_seed

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--run_dir", required=True, help="Drive 위 run 폴더")
    ap.add_argument("--project_root", default=None, help="데이터 상대 경로 기준(기본: config의 프로젝트 폴더)")
    ap.add_argument("--time_budget_min", type=float, default=0, help="0이면 제한 없음")
    ap.add_argument("--max_steps", type=int, default=-1, help="시험 실행용")
    ap.add_argument("--longest_first", action="store_true",
                    help="스모크용: 긴 행부터 섞지 않고 학습해 최대 메모리를 처음 몇 step에서 잰다")
    a = ap.parse_args(argv)

    cfg = load_config(a.config)
    if not models.model_cfg(cfg).get("id"):
        raise SystemExit("모델이 없습니다: run 설정 extends에 configs/models/<모델>.yaml을 넣으세요")
    root = Path(a.project_root) if a.project_root else Path(a.config).resolve().parent.parent
    run_dir = Path(a.run_dir)
    t = cfg["train"]
    set_seed(t.get("seed", 0))

    model, tok = load_model(cfg)
    train_ds, drop_tr = load_split(cfg, "train", root, tok)
    valid_ds, drop_va = load_split(cfg, "valid", root, tok) if cfg["data"].get("valid") else ([], 0)
    if a.longest_first:
        train_ds.sort(key=lambda e: -len(e["input_ids"]))
    longest = max((len(e["input_ids"]) for e in train_ds), default=0)

    resume = runstate.last_checkpoint(run_dir)
    prev = runstate.read_status(run_dir)
    (run_dir / "config.resolved.yaml").parent.mkdir(parents=True, exist_ok=True)
    (run_dir / "config.resolved.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

    steps_per_epoch = math.ceil(len(train_ds) / (t["per_device_batch"] * t["grad_accum"]))
    total = a.max_steps if a.max_steps > 0 else steps_per_epoch * t["epochs"]
    runstate.write_status(
        run_dir, state="running", max_steps=total, n_train=len(train_ds), n_valid=len(valid_ds),
        dropped_too_long={"train": drop_tr, "valid": drop_va}, longest_train_tokens=longest,
        longest_first=a.longest_first,
        resumed_from=str(resume) if resume else None,
        sessions=prev.get("sessions", 0) + 1,
        gpu=torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
    )

    started = time.time()

    class Watch(TrainerCallback):
        def on_log(self, args, state, control, logs=None, **kw):
            rec = {"step": state.global_step, **(logs or {}), "t": runstate.now()}
            runstate.append_log(run_dir, rec)
            fields = {"step": state.global_step}
            if "eval_loss" in (logs or {}):
                cur = runstate.read_status(run_dir).get("best_eval_loss")
                if cur is None or logs["eval_loss"] < cur:
                    fields.update(best_eval_loss=logs["eval_loss"], best_step=state.global_step)
            if torch.cuda.is_available():
                fields["peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
            runstate.write_status(run_dir, **fields)

        def on_step_end(self, args, state, control, **kw):
            if a.time_budget_min and (time.time() - started) / 60 > a.time_budget_min:
                control.should_save = True
                control.should_training_stop = True
                runstate.write_status(run_dir, state="paused_time_budget", step=state.global_step)

    use_eval = bool(valid_ds) and t.get("eval_every_steps")
    dt = compute_dtype()
    args = TrainingArguments(
        output_dir=str(run_dir / "checkpoints"),
        per_device_train_batch_size=t["per_device_batch"],
        per_device_eval_batch_size=t.get("eval_batch", t["per_device_batch"]),
        gradient_accumulation_steps=t["grad_accum"],
        learning_rate=float(t["lr"]),
        num_train_epochs=t["epochs"],
        max_steps=a.max_steps,
        warmup_steps=float(t.get("warmup_ratio", 0.05)),  # transformers 5: 0~1 실수는 비율
        lr_scheduler_type=t.get("scheduler", "cosine"),
        weight_decay=t.get("weight_decay", 0.0),
        max_grad_norm=t.get("max_grad_norm", 1.0),
        logging_steps=t.get("log_every_steps", 5),
        save_strategy="steps",
        save_steps=t.get("save_every_steps", 50),
        save_total_limit=t.get("save_total_limit", 2),
        eval_strategy="steps" if use_eval else "no",
        eval_steps=t.get("eval_every_steps") if use_eval else None,
        fp16=dt == torch.float16,
        bf16=dt == torch.bfloat16,
        optim=t.get("optim", "paged_adamw_8bit" if torch.cuda.is_available() else "adamw_torch"),
        seed=t.get("seed", 0),
        report_to=[],
        remove_unused_columns=False,
        dataloader_num_workers=0,
    )
    trainer = trainer_class(t.get("answer_only_logits", True), in_order=a.longest_first)(
        model=model,
        args=args,
        train_dataset=train_ds,
        eval_dataset=valid_ds if use_eval else None,
        data_collator=Collator(tok.pad_token_id),
        callbacks=[Watch()],
    )
    try:
        trainer.train(resume_from_checkpoint=str(resume) if resume else None)
    except Exception as e:
        runstate.write_status(run_dir, state="failed", error=f"{type(e).__name__}: {e}"[:500])
        raise

    if runstate.read_status(run_dir).get("state") == "paused_time_budget":
        print("시간 예산 도달: 체크포인트 저장 후 멈춤. 같은 셀을 다시 실행하면 이어갑니다.")
        return 0
    model.save_pretrained(run_dir / "adapter")
    tok.save_pretrained(run_dir / "adapter")
    runstate.write_status(run_dir, state="trained", step=trainer.state.global_step,
                          train_minutes_this_session=round((time.time() - started) / 60, 1))
    print(json.dumps(runstate.read_status(run_dir), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
