"""정답 구간 logits만으로 계산한 손실이 전체 logits 손실과 같은지, 누적 배치 학습 결과도 같은지 확인한다.
Gemma 4는 층별 임베딩표가 CPU에 고정되는지도 본다. torch/transformers가 없으면 건너뛴다. 네트워크 불필요."""
import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
from sqw import models, train  # noqa: E402


def tiny_llama():
    from transformers import LlamaConfig, LlamaForCausalLM

    torch.manual_seed(0)
    return LlamaForCausalLM(LlamaConfig(vocab_size=97, hidden_size=32, intermediate_size=64, num_hidden_layers=2,
                                        num_attention_heads=4, num_key_value_heads=2, max_position_embeddings=128,
                                        pad_token_id=0, eos_token_id=2))


def rows(n=4):
    """프롬프트 길이·정답 길이가 서로 다른 행. 정답은 끝에 있다(train.encode와 같음)."""
    g = torch.Generator().manual_seed(1)
    out = []
    for i in range(n):
        p, a = 9 + 5 * i, 2 + 3 * (i % 3)
        ids = torch.randint(3, 97, (p + a,), generator=g).tolist()
        out.append({"input_ids": ids, "labels": [-100] * p + ids[p:]})
    return out


def test_answer_window():
    lab = torch.tensor([[-100, -100, 5, 6, -100], [-100, -100, -100, 7, -100]])
    assert train.answer_window(lab) == 4  # 위치 1부터: 위치 1의 출력이 토큰 2(정답 첫 토큰)를 예측
    assert train.answer_window(torch.full((1, 6), -100)) == 1


def test_loss_matches_full_logits():
    model = tiny_llama().eval()
    batch = train.Collator(0)(rows())  # 길이가 달라 오른쪽 패딩이 생긴다
    with torch.no_grad():
        full = model(**batch).loss
        got, out = train.answer_only_loss(model, batch)
    assert out.logits.shape[1] < batch["input_ids"].shape[1]
    assert torch.allclose(got, full, atol=1e-6)


def test_trainer_same_weights_with_grad_accum(tmp_path):
    """누적 2회 × 2스텝 학습 뒤 가중치가 기본 Trainer와 같아야 한다(손실 정규화가 맞는지)."""
    from transformers import TrainingArguments

    data = rows(4)
    params = []
    for answer_only in (False, True):
        model = tiny_llama()
        args = TrainingArguments(output_dir=str(tmp_path / str(answer_only)), per_device_train_batch_size=1,
                                 gradient_accumulation_steps=2, max_steps=2, learning_rate=1.0, warmup_steps=0, max_grad_norm=0,
                                 lr_scheduler_type="constant", optim="sgd", report_to=[], save_strategy="no",
                                 remove_unused_columns=False, use_cpu=True, seed=0, data_seed=0)
        tr = train.trainer_class(answer_only)(model=model, args=args, train_dataset=data, data_collator=train.Collator(0))
        tr.train()
        params.append(torch.cat([p.detach().flatten() for p in model.parameters()]))
    init = tiny_llama_params()
    d0, d1 = params[0] - init, params[1] - init
    assert d0.abs().max() > 1e-3, "학습이 일어나지 않음"
    assert torch.allclose(d1, d0, rtol=1e-3, atol=1e-6)  # 손실을 2배로 잘못 나누면 변화량이 절반이 된다


def tiny_llama_params():
    return torch.cat([p.detach().flatten() for p in tiny_llama().parameters()])


def test_gemma4_loss_and_ple_pinned(tmp_path, monkeypatch):
    import types

    if not hasattr(transformers, "Gemma4Config"):
        pytest.skip("Gemma 4를 지원하지 않는 transformers")
    tiny = {"num_hidden_layers": 1, "hidden_size": 32, "intermediate_size": 64, "num_attention_heads": 2}
    conf = transformers.Gemma4Config(
        text_config={**tiny, "num_hidden_layers": 4, "num_key_value_heads": 1, "head_dim": 16, "vocab_size": 512,
                     "vocab_size_per_layer_input": 512, "hidden_size_per_layer_input": 8, "num_kv_shared_layers": 2,
                     "layer_types": ["sliding_attention", "full_attention"] * 2, "sliding_window": 16},
        vision_config={**tiny, "num_key_value_heads": 2, "head_dim": 16}, audio_config=tiny, eos_token_id=[1, 106])
    torch.manual_seed(0)
    transformers.AutoModelForImageTextToText.from_config(conf).save_pretrained(tmp_path)
    (tmp_path / "generation_config.json").unlink(missing_ok=True)
    monkeypatch.setattr(models, "load_tokenizer", lambda cfg: types.SimpleNamespace())
    model, _ = models.load_base({"model": {"id": str(tmp_path), "family": "gemma4", "ple_offload": "cpu"}})
    model.eval()
    batch = train.Collator(0)([{**r, "input_ids": [t + 200 for t in r["input_ids"]],
                                "labels": [t + 200 if t != -100 else t for t in r["labels"]]} for r in rows()])
    with torch.no_grad():
        full = model(**batch).loss
        got, _ = train.answer_only_loss(model, batch)
    assert torch.allclose(got, full, atol=1e-5)
    # 모델 전체를 옮기거나 형식을 바꿔도 층별 임베딩표는 그대로(CPU, 원래 형식)
    emb = next(m for n, m in model.named_modules() if n.endswith("embed_tokens_per_layer"))
    before = emb.weight.dtype
    model.to(torch.float64)
    assert emb.weight.device.type == "cpu" and emb.weight.dtype == before
    assert next(model.lm_head.parameters()).dtype == torch.float64


def test_in_order_sampler(tmp_path):
    from torch.utils.data import SequentialSampler
    from transformers import TrainingArguments

    args = TrainingArguments(output_dir=str(tmp_path), use_cpu=True, report_to=[], remove_unused_columns=False)
    for in_order, want in ((True, True), (False, False)):
        tr = train.trainer_class(True, in_order)(model=tiny_llama(), args=args, train_dataset=rows(4),
                                                 data_collator=train.Collator(0))
        assert isinstance(tr._get_train_sampler(), SequentialSampler) is want
