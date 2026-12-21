"""모델 계열별 로드 규칙. 설정의 `model.family`로 고른다 (configs/models/*.yaml).

계열마다 파일럿(opis-gold-benchmarks, 2026-12)에서 확인한 처리를 담는다.
- gemma4   : 멀티모달 클래스로 로드 → 비전·오디오 타워 제거, T4(<20GiB)에서는 층별 임베딩표(PLE)를 CPU에 둠
- qwen3    : 사전 4bit(unsloth bnb) 가중치, 채팅 템플릿에 enable_thinking=False
- exaone3.5: 리비전 고정, 원격 코드 대신 transformers의 Llama 코드로 로드(가중치 이름만 바꿈)
- generic  : 그 밖의 AutoModelForCausalLM
"""
from __future__ import annotations

try:
    import torch
except ImportError:  # 로컬(설정 확인·채점)은 torch 없이 돈다. 로드 함수는 Colab에서만 쓴다
    torch = None


def compute_dtype():
    """T4는 bf16을 흉내만 낸다(기본 is_bf16_supported()는 True). 그대로 쓰면 메모리 절약형 어텐션이
    안 돼 긴 입력에서 OOM이 난다(2026-12-19 Kaggle). 하드웨어가 지원할 때만 bf16."""
    if torch.cuda.is_available() and torch.cuda.is_bf16_supported(including_emulation=False):
        return torch.bfloat16
    return torch.float16 if torch.cuda.is_available() else torch.float32


def model_cfg(cfg: dict) -> dict:
    m = dict(cfg.get("model") or {})
    m.setdefault("id", cfg.get("base_model"))
    m.setdefault("family", "generic")
    m.setdefault("trust_remote_code", cfg.get("trust_remote_code", False))
    return m


def hub_kwargs(m: dict) -> dict:
    kw = {}
    if m.get("trust_remote_code"):
        kw["trust_remote_code"] = True
    if m.get("revision"):
        kw["revision"] = m["revision"]
    return kw


def chat_kwargs(cfg: dict) -> dict:
    return dict(model_cfg(cfg).get("chat_template_kwargs") or {})


def load_tokenizer(cfg: dict, path: str | None = None):
    from transformers import AutoTokenizer

    m = model_cfg(cfg)
    tok = AutoTokenizer.from_pretrained(path or m["id"], **hub_kwargs(m))
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    return tok


def _bnb(cfg: dict):
    from transformers import BitsAndBytesConfig

    q = cfg.get("quant", {})
    return BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type=q.get("quant_type", "nf4"),
        bnb_4bit_use_double_quant=q.get("double_quant", True),
        bnb_4bit_compute_dtype=compute_dtype(),
    )


def _avoid_math_attention() -> None:
    """T4(플래시 어텐션 없음)에서 긴 입력 OOM을 막는다.
    transformers가 넘기는 enable_gqa=True를 PyTorch의 메모리 절약형 어텐션은 받지 않아, 길이의 제곱만큼
    메모리를 쓰는 math 방식으로 넘어간다(2026-12-19 Kaggle). 옵션을 끄면 키·값을 미리 펼쳐 넘기며 계산은 같다."""
    if not torch.cuda.is_available() or torch.cuda.get_device_properties(0).major >= 8:
        return
    import transformers.integrations.sdpa_attention as sa

    if hasattr(sa, "use_gqa_in_sdpa"):
        sa.use_gqa_in_sdpa = lambda *_a, **_k: False
    # 실제로 절약형을 쓸 수 있는지 작은 입력으로 확인해 로그에 남긴다
    from torch.nn.attention import SDPBackend, sdpa_kernel

    x = torch.zeros(1, 4, 8, 16, device="cuda", dtype=compute_dtype())
    try:
        with sdpa_kernel(SDPBackend.EFFICIENT_ATTENTION):
            torch.nn.functional.scaled_dot_product_attention(x, x, x, is_causal=True)
        print(f"메모리 절약형 어텐션 사용 가능 ({x.dtype})", flush=True)
    except RuntimeError as e:
        print("경고: 메모리 절약형 어텐션을 쓸 수 없음:", e, flush=True)


def _set_4bit_compute_dtype(model, dtype) -> None:
    """사전 4bit 가중치는 저장된 설정의 계산 형식(bf16)을 따른다. 이 GPU에 맞는 형식으로 바꾼다.
    from_pretrained(dtype=fp16)을 줘도 압축하지 않은 층(임베딩·norm 등)은 bf16으로 남으므로 함께 바꾼다."""
    for mod in model.modules():
        if getattr(mod, "compute_dtype", None) is not None and hasattr(mod, "compute_type_is_set"):
            mod.compute_dtype = dtype
    for p in model.parameters():  # 4bit 가중치는 uint8이라 걸리지 않는다
        if p.dtype in (torch.bfloat16, torch.float16) and p.dtype != dtype:
            p.data = p.data.to(dtype)


# EXAONE 3.5 가중치 이름 → Llama 이름 (정규식. transformers가 묶음은 \1 하나만 지원한다)
EXAONE_TO_LLAMA = {
    r"^transformer\.wte\.": "model.embed_tokens.",
    r"^transformer\.ln_f\.": "model.norm.",
    r"^transformer\.h\.(\d+)\.ln_1\.": r"model.layers.\1.input_layernorm.",
    r"^transformer\.h\.(\d+)\.ln_2\.": r"model.layers.\1.post_attention_layernorm.",
    r"^transformer\.h\.(\d+)\.attn\.attention\.out_proj\.": r"model.layers.\1.self_attn.o_proj.",
    r"^transformer\.h\.(\d+)\.attn\.attention\.q_proj\.": r"model.layers.\1.self_attn.q_proj.",
    r"^transformer\.h\.(\d+)\.attn\.attention\.k_proj\.": r"model.layers.\1.self_attn.k_proj.",
    r"^transformer\.h\.(\d+)\.attn\.attention\.v_proj\.": r"model.layers.\1.self_attn.v_proj.",
    r"^transformer\.h\.(\d+)\.mlp\.c_fc_0\.": r"model.layers.\1.mlp.gate_proj.",
    r"^transformer\.h\.(\d+)\.mlp\.c_fc_1\.": r"model.layers.\1.mlp.up_proj.",
    r"^transformer\.h\.(\d+)\.mlp\.c_proj\.": r"model.layers.\1.mlp.down_proj.",
}


def exaone_llama_config(m: dict):
    """EXAONE 3.5의 config.json → LlamaConfig. 원격 코드를 실행하지 않고 JSON만 읽는다."""
    import json
    from pathlib import Path

    from transformers import LlamaConfig

    local = Path(m["id"]) / "config.json"
    if not local.exists():
        from huggingface_hub import hf_hub_download
        local = Path(hf_hub_download(m["id"], "config.json", revision=m.get("revision")))
    c = json.loads(local.read_text(encoding="utf-8"))
    rope = dict(c.get("rope_parameters") or c.get("rope_scaling") or {"rope_type": "default"})
    rope.setdefault("rope_theta", c.get("rope_theta", 10000.0))
    return LlamaConfig(
        vocab_size=c["vocab_size"], hidden_size=c["hidden_size"], intermediate_size=c["intermediate_size"],
        num_hidden_layers=c["num_layers"], num_attention_heads=c["num_attention_heads"],
        num_key_value_heads=c["num_key_value_heads"], head_dim=c.get("head_dim"), hidden_act=c["activation_function"],
        rms_norm_eps=c["layer_norm_epsilon"], max_position_embeddings=c["max_position_embeddings"], rope_parameters=rope,
        tie_word_embeddings=c["tie_word_embeddings"], attention_bias=False, mlp_bias=False,
        bos_token_id=c["bos_token_id"], eos_token_id=c["eos_token_id"], pad_token_id=c["pad_token_id"])


def _load_exaone(m: dict, kw: dict):
    """EXAONE 3.5를 transformers의 Llama 코드로 불러온다(구조와 계산이 같고 이름만 다르다).
    허브의 원격 코드는 transformers 5.25.1에서 오류가 나고, 고쳐도 generate의 캐시가 어긋나
    오류 없이 틀린 글을 만든다(2026-12-19 작은 모델로 확인)."""
    from transformers import LlamaForCausalLM

    kw = {k: v for k, v in kw.items() if k != "trust_remote_code"}
    model, info = LlamaForCausalLM.from_pretrained(
        m["id"], config=exaone_llama_config(m), key_mapping=EXAONE_TO_LLAMA, output_loading_info=True, **kw)
    bad = {k: sorted(map(str, info[k]))[:5] for k in ("missing_keys", "unexpected_keys", "mismatched_keys") if info.get(k)}
    if bad:
        raise RuntimeError(f"EXAONE 가중치 이름이 맞지 않음: {bad}")
    return model


def _gemma4_text_only(model, ple_offload: str = "auto") -> None:
    inner = model.model if hasattr(model, "model") else model
    for name in ["vision_tower", "audio_tower", "embed_vision", "embed_audio"]:
        if getattr(inner, name, None) is not None:
            setattr(inner, name, None)
    if ple_offload == "auto":
        small = torch.cuda.is_available() and torch.cuda.get_device_properties(0).total_memory < 20 * 2**30
        ple_offload = "cpu" if small else "gpu"
    if ple_offload != "cpu":
        return
    emb = next((mod for n, mod in model.named_modules() if n.endswith("embed_tokens_per_layer")), None)
    if emb is None:
        return
    emb.to("cpu")
    # 고정: 뒤에 모델 전체를 .to(cuda) 해도(Trainer·accelerate) 이 표는 CPU에 남게 한다.
    # 파일럿 Colab 스모크에서 표만 GPU로 돌아가 장치 불일치가 났다(opis-gold-benchmarks common.py).
    emb._apply = lambda fn, recurse=True: emb
    state = {"dev": next(model.parameters()).device}

    def pre(module, args, kwargs):
        for v in list(args) + list(kwargs.values()):
            if torch.is_tensor(v):
                state["dev"] = v.device  # 결과는 입력이 있던 장치로 돌려준다
                break
        args = tuple(a.to("cpu") if torch.is_tensor(a) else a for a in args)
        return args, {k: (v.to("cpu") if torch.is_tensor(v) else v) for k, v in kwargs.items()}

    emb.register_forward_pre_hook(pre, with_kwargs=True)
    emb.register_forward_hook(lambda mod, a, out: out.to(state["dev"]))


def load_base(cfg: dict):
    """4bit 베이스 모델(어댑터 없음)과 토크나이저."""
    import transformers

    m = model_cfg(cfg)
    fam = m["family"]
    tok = load_tokenizer(cfg)
    _avoid_math_attention()
    kw = {"dtype": compute_dtype(), **hub_kwargs(m)}
    if torch.cuda.is_available():
        kw["device_map"] = {"": 0}
        if cfg.get("quant", {}).get("load_in_4bit", True) and not m.get("prequantized"):
            kw["quantization_config"] = _bnb(cfg)
    cls = transformers.AutoModelForCausalLM
    if fam == "gemma4" and m.get("multimodal_class", True):
        cls = transformers.AutoModelForImageTextToText
    if fam == "gemma4":  # 허브의 사전 컴파일 커널로 층을 바꿔 끼우지 않는다(파일럿과 같은 조건)
        kw["use_kernels"] = False
    model = _load_exaone(m, kw) if fam == "exaone3.5" else cls.from_pretrained(m["id"], **kw)
    if m.get("prequantized"):
        _set_4bit_compute_dtype(model, compute_dtype())
    if fam == "gemma4":
        _gemma4_text_only(model, m.get("ple_offload", "auto"))
    return model, tok


def lora_targets(cfg: dict):
    lc = cfg["lora"]
    return lc.get("target_modules") or model_cfg(cfg).get("lora_targets") or "all-linear"
