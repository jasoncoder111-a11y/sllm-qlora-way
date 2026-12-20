"""T4처럼 bf16을 흉내만 내는 GPU에서 fp16을 고르는지, 사전 4bit 층의 계산 형식을 바꾸는지 확인한다."""
import pytest

torch = pytest.importorskip("torch")
from sqw import models  # noqa: E402


@pytest.mark.parametrize("native,expected", [(False, "float16"), (True, "bfloat16")])
def test_compute_dtype_needs_native_bf16(monkeypatch, native, expected):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "is_bf16_supported", lambda including_emulation=True: native or including_emulation)
    assert models.compute_dtype() == getattr(torch, expected)


def test_set_4bit_compute_dtype():
    quant, plain = torch.nn.Linear(2, 2), torch.nn.Linear(2, 2)
    quant.compute_dtype, quant.compute_type_is_set = torch.bfloat16, True
    models._set_4bit_compute_dtype(torch.nn.Sequential(quant, plain), torch.float16)
    assert quant.compute_dtype == torch.float16 and not hasattr(plain, "compute_dtype")


def test_exaone_loads_as_llama(tmp_path):
    """EXAONE 이름으로 저장한 작은 모델을 load_base로 불러와 같은 출력이 나오는지. 이름이 틀리면 멈춘다."""
    import json

    pytest.importorskip("transformers")
    from safetensors.torch import save_file
    from transformers import LlamaForCausalLM

    conf = {"vocab_size": 64, "hidden_size": 32, "intermediate_size": 48, "num_layers": 2, "num_attention_heads": 4,
            "num_key_value_heads": 2, "head_dim": 8, "activation_function": "silu", "layer_norm_epsilon": 1e-5,
            "max_position_embeddings": 128, "rope_theta": 1e6, "tie_word_embeddings": False,
            "bos_token_id": 1, "eos_token_id": 2, "pad_token_id": 0, "model_type": "exaone"}
    (tmp_path / "config.json").write_text(json.dumps(conf))
    m = {"id": str(tmp_path)}
    ref = LlamaForCausalLM(models.exaone_llama_config(m)).eval()
    back = [("model.embed_tokens", "transformer.wte"), ("model.norm", "transformer.ln_f"), ("model.layers", "transformer.h"),
            ("input_layernorm", "ln_1"), ("post_attention_layernorm", "ln_2"), ("self_attn.o_proj", "attn.attention.out_proj"),
            ("self_attn.", "attn.attention."), ("gate_proj", "c_fc_0"), ("up_proj", "c_fc_1"), ("down_proj", "c_proj")]
    state = {}
    for k, v in ref.state_dict().items():
        for a, b in back:
            k = k.replace(a, b)
        state[k] = v.clone().contiguous()
    save_file(state, tmp_path / "model.safetensors", metadata={"format": "pt"})
    x = torch.arange(3, 23)[None]
    got = models._load_exaone(m, {"dtype": torch.float32}).eval()
    with torch.no_grad():
        assert torch.equal(got(x).logits, ref(x).logits)
    state["transformer.h.0.attn.attention.oops.weight"] = state.pop("transformer.h.0.attn.attention.q_proj.weight")
    save_file(state, tmp_path / "model.safetensors", metadata={"format": "pt"})
    with pytest.raises(RuntimeError, match="이름이 맞지 않음"):
        models._load_exaone(m, {"dtype": torch.float32})


@pytest.mark.parametrize("major", [7, 8])
def test_gqa_option_off_only_without_flash(monkeypatch, major):
    """T4(major 7)에서는 enable_gqa 없이, 키·값을 펼쳐 넘긴다. 출력은 같아야 한다."""
    import types

    pytest.importorskip("transformers")
    import transformers.integrations.sdpa_attention as sa
    from transformers import LlamaConfig, LlamaForCausalLM

    F, orig, seen = torch.nn.functional, torch.nn.functional.scaled_dot_product_attention, []

    def spy(q, k, v, **kw):
        seen.append((bool(kw.get("enable_gqa")), q.shape[1] == k.shape[1]))
        return orig(q, k, v, **kw)

    monkeypatch.setattr(F, "scaled_dot_product_attention", spy)
    monkeypatch.setattr(sa, "use_gqa_in_sdpa", lambda *a, **k: True)
    model = LlamaForCausalLM(LlamaConfig(vocab_size=64, hidden_size=32, intermediate_size=48, num_hidden_layers=1,
                                         num_attention_heads=4, num_key_value_heads=2)).eval()
    x = torch.arange(3, 23)[None]
    with torch.no_grad():
        want = model(x).logits
        assert seen[-1] == (True, False)
        real_zeros = torch.zeros
        monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
        monkeypatch.setattr(torch.cuda, "get_device_properties", lambda *_: types.SimpleNamespace(major=major))
        monkeypatch.setattr(models, "compute_dtype", lambda: torch.float32)
        monkeypatch.setattr(torch, "zeros", lambda *a, **k: real_zeros(*a, **{**k, "device": "cpu"}))
        models._avoid_math_attention()
        monkeypatch.setattr(torch, "zeros", real_zeros)
        got = model(x).logits
    assert seen[-1] == ((False, True) if major < 8 else (True, False))
    assert torch.allclose(got, want, atol=1e-5)


def test_gemma4_text_only_generates_and_stops(tmp_path, monkeypatch):
    """작은 Gemma 4를 load_base로 불러와(타워 제거, 층별 임베딩 CPU 훅, 허브 커널 끔) 캐시 생성이 맞고 <turn|>에서 멈추는지."""
    import types

    transformers = pytest.importorskip("transformers")
    if not hasattr(transformers, "Gemma4Config"):
        pytest.skip("Gemma 4를 지원하지 않는 transformers")
    tiny = {"num_hidden_layers": 1, "hidden_size": 32, "intermediate_size": 64, "num_attention_heads": 2}
    conf = transformers.Gemma4Config(
        text_config={**tiny, "num_hidden_layers": 4, "num_key_value_heads": 1, "head_dim": 16, "vocab_size": 512,
                     "vocab_size_per_layer_input": 512, "hidden_size_per_layer_input": 8, "num_kv_shared_layers": 0,
                     "layer_types": ["sliding_attention", "full_attention"] * 2, "sliding_window": 16},
        vision_config={**tiny, "num_key_value_heads": 2, "head_dim": 16}, audio_config=tiny, eos_token_id=[1, 106])
    torch.manual_seed(0)
    transformers.AutoModelForImageTextToText.from_config(conf).save_pretrained(tmp_path)
    (tmp_path / "generation_config.json").unlink(missing_ok=True)  # 허브의 QAT 저장소에는 없다
    monkeypatch.setattr(models, "load_tokenizer", lambda cfg: types.SimpleNamespace())
    model, _ = models.load_base({"model": {"id": str(tmp_path), "family": "gemma4", "ple_offload": "cpu"}})
    model.eval()
    assert model.model.vision_tower is None and model.model.audio_tower is None and not model.use_kernels
    x = torch.arange(110, 160)[None]
    with torch.no_grad():
        y = x
        for _ in range(6):
            y = torch.cat([y, model(input_ids=y, use_cache=False).logits[:, -1:].argmax(-1)], 1)
        got = model.generate(input_ids=x, max_new_tokens=6, do_sample=False, pad_token_id=0)
        assert torch.equal(got, y[:, : got.shape[1]]) and got.shape[1] > x.shape[1]
        model.lm_head.register_forward_hook(lambda m, i, out: out.index_fill(-1, torch.tensor([106]), 1e4))
        assert model.generate(input_ids=x, max_new_tokens=6, do_sample=False, pad_token_id=0).shape[1] == x.shape[1] + 1


def test_prequantized_bf16_becomes_fp16(tmp_path, monkeypatch):
    """bf16으로 저장한 사전 4bit Qwen3을 T4 조건으로 불러오면 어텐션 입력이 모두 fp16이어야 한다."""
    import types

    pytest.importorskip("bitsandbytes")
    from transformers import BitsAndBytesConfig, Qwen3Config, Qwen3ForCausalLM

    bf16, fp16 = torch.bfloat16, torch.float16
    conf = Qwen3Config(vocab_size=64, hidden_size=32, intermediate_size=48, num_hidden_layers=1, num_attention_heads=4,
                       num_key_value_heads=2, head_dim=8)
    Qwen3ForCausalLM(conf).to(bf16).save_pretrained(tmp_path / "fp")
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=bf16)
    Qwen3ForCausalLM.from_pretrained(tmp_path / "fp", quantization_config=quant, dtype=bf16,
                                     device_map={"": "cpu"}).save_pretrained(tmp_path / "q4")
    monkeypatch.setattr(models, "compute_dtype", lambda: fp16)
    monkeypatch.setattr(models, "load_tokenizer", lambda cfg: types.SimpleNamespace())
    model, _ = models.load_base({"model": {"id": str(tmp_path / "q4"), "family": "qwen3", "prequantized": True}})
    assert any(type(p).__name__ == "Params4bit" for p in model.parameters())
    seen, orig = set(), torch.nn.functional.scaled_dot_product_attention

    def spy(q, k, v, **kw):
        seen.update((q.dtype, k.dtype, v.dtype))
        return orig(q, k, v, **kw)

    monkeypatch.setattr(torch.nn.functional, "scaled_dot_product_attention", spy)
    with torch.no_grad():
        out = model(torch.arange(3, 13)[None]).logits
    assert seen == {fp16} and torch.isfinite(out).all()
