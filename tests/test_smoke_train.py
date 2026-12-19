"""CPU에서 아주 작은 무작위 Llama로 학습 → 중단 → 재개 → 추론 → 채점 전 과정을 확인한다.
torch/transformers/peft가 없으면 건너뛴다. 네트워크 불필요."""
import json
import shutil
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
pytest.importorskip("peft")

ROOT = Path(__file__).resolve().parents[1]


def make_tiny_model(path: Path):
    from tokenizers import Tokenizer, models, pre_tokenizers, trainers
    from transformers import LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast

    corpus = ["<|user|> <|assistant|> 사건 원인 판정 weak not_weak label reason 절차 미준수 교육 부족"] * 20
    tk = Tokenizer(models.BPE(unk_token="<unk>"))
    tk.pre_tokenizer = pre_tokenizers.ByteLevel()
    tk.train_from_iterator(corpus, trainers.BpeTrainer(vocab_size=300, special_tokens=["<unk>", "<pad>", "</s>"],
                                                       initial_alphabet=pre_tokenizers.ByteLevel.alphabet()))
    tok = PreTrainedTokenizerFast(tokenizer_object=tk, unk_token="<unk>", pad_token="<pad>", eos_token="</s>")
    tok.save_pretrained(path)
    cfg = LlamaConfig(vocab_size=len(tok), hidden_size=32, intermediate_size=64, num_hidden_layers=2,
                      num_attention_heads=4, num_key_value_heads=2, max_position_embeddings=512,
                      pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    LlamaForCausalLM(cfg).save_pretrained(path)


def test_train_resume_predict_score(tmp_path):
    from sqw import predict, runstate, score, train

    model_dir = tmp_path / "tiny"
    make_tiny_model(model_dir)
    proj = tmp_path / "proj"
    shutil.copytree(ROOT / "projects" / "_template", proj)
    rows = [{"id": str(i), "group": f"g{i % 5}", "messages": [
        {"role": "user", "content": f"사건 {i} 원인 판정"},
        {"role": "assistant", "content": json.dumps({"label": "weak" if i % 2 else "not_weak"})}]} for i in range(24)]
    (proj / "data").mkdir(exist_ok=True)
    for name, part in [("train", rows[:16]), ("valid", rows[16:20]), ("test", rows[20:])]:
        (proj / "data" / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in part))
    base = proj / "config" / "base.yaml"
    text = base.read_text() + f"\nmodel: {{id: '{model_dir}', family: generic}}\n"
    text = text.replace("  # target_modules:", "  target_modules: all-linear  #")
    text = text.replace("grad_accum: 8", "grad_accum: 2").replace("save_every_steps: 25", "save_every_steps: 2")
    text = text.replace("eval_every_steps: 50", "eval_every_steps: 2").replace("max_new_tokens: 256", "max_new_tokens: 8")
    base.write_text(text)
    cfg = proj / "runs" / "r000-smoke.yaml"
    cfg.write_text("extends: ../config/base.yaml\nrun: {id: r000-smoke}\n")
    run = tmp_path / "drive" / "runs" / "r000"

    # 0) 시간 예산 초과 → 저장 후 멈춤(paused_time_budget)
    tb = tmp_path / "drive" / "runs" / "tb"
    assert train.main(["--config", str(cfg), "--run_dir", str(tb), "--project_root", str(proj),
                       "--max_steps", "4", "--time_budget_min", "0.000001"]) == 0
    assert runstate.read_status(tb)["state"] == "paused_time_budget"
    assert runstate.last_checkpoint(tb) is not None and not (tb / "adapter").exists()

    # 1) 4 step까지 학습 → 끊긴 것처럼 멈춤
    assert train.main(["--config", str(cfg), "--run_dir", str(run), "--project_root", str(proj), "--max_steps", "4"]) == 0
    assert runstate.last_checkpoint(run).name == "checkpoint-4"
    # 2) 같은 명령, 더 긴 목표 → 재개
    assert train.main(["--config", str(cfg), "--run_dir", str(run), "--project_root", str(proj), "--max_steps", "6"]) == 0
    st = runstate.read_status(run)
    assert st["state"] == "trained" and st["step"] == 6 and st["sessions"] == 2
    assert st["resumed_from"].endswith("checkpoint-4")
    assert (run / "adapter" / "adapter_config.json").exists()
    # 3) 추론 + 이어하기
    out = run / "predictions" / "valid.jsonl"
    args = ["--config", str(cfg), "--split", "valid", "--project_root", str(proj), "--adapter", str(run / "adapter"), "--out", str(out)]
    assert predict.main(args + ["--limit", "2"]) == 0
    with out.open("a", encoding="utf-8") as f:  # 저장 중 끊긴 줄
        f.write('{"id": "18", "predic')
    assert predict.main(args) == 0
    assert sorted(json.loads(l)["id"] for l in out.read_text().splitlines()) == ["16", "17", "18", "19"]
    st = runstate.read_status(run)
    assert st["state"] == "trained" and st["predict"]["valid"]["n"] == 4
    # 4) 로컬 채점
    res = score.score_file(score.load_scorer(str(proj / "eval" / "scorer.py")), [json.loads(l) for l in out.open()])
    assert res["n"] == 4 and "parse_ok" in res["metrics"]
