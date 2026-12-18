"""모델 계열별 로드 규칙. 설정의 `model.family`로 고른다 (configs/models/*.yaml).

계열마다 파일럿(opis-gold-benchmarks, 2026-12)에서 확인한 처리를 담는다.
- gemma4   : 멀티모달 클래스로 로드 → 비전·오디오 타워 제거, T4(<20GiB)에서는 층별 임베딩표(PLE)를 CPU에 둠
- qwen3    : 사전 4bit(unsloth bnb) 가중치, 채팅 템플릿에 enable_thinking=False
- exaone3.5: trust_remote_code + 리비전 고정, 입력 임베딩 이름(wte) 보정
- generic  : 그 밖의 AutoModelForCausalLM
"""
from __future__ import annotations

try:
    import torch
except ImportError:  # 로컬(설정 확인·채점)은 torch 없이 돈다. 로드 함수는 Colab에서만 쓴다
    torch = None


def compute_dtype():
    if torch.cuda.is_available() and torch.cuda.is_bf16_supported():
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


def _patch_exaone(m: dict) -> None:
    """EXAONE 3.5 원격 코드는 get_input_embeddings가 없어 transformers 5에서
    enable_input_require_grads가 실패한다. 임베딩 이름 wte를 알려 준다(가중치·연산 동일)."""
    from transformers.dynamic_module_utils import get_class_from_dynamic_module

    kw = {"revision": m["revision"]} if m.get("revision") else {}
    cls = get_class_from_dynamic_module("modeling_exaone.ExaoneModel", m["id"], **kw)
    cls._input_embed_layer = "wte"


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
    target = next(model.parameters()).device
    emb.to("cpu")

    def pre(module, args, kwargs):
        args = tuple(a.to("cpu") if torch.is_tensor(a) else a for a in args)
        return args, {k: (v.to("cpu") if torch.is_tensor(v) else v) for k, v in kwargs.items()}

    emb.register_forward_pre_hook(pre, with_kwargs=True)
    emb.register_forward_hook(lambda mod, a, out: out.to(target))


def load_base(cfg: dict):
    """4bit 베이스 모델(어댑터 없음)과 토크나이저."""
    import transformers

    m = model_cfg(cfg)
    fam = m["family"]
    tok = load_tokenizer(cfg)
    kw = {"dtype": compute_dtype(), **hub_kwargs(m)}
    if torch.cuda.is_available():
        kw["device_map"] = {"": 0}
        if cfg.get("quant", {}).get("load_in_4bit", True) and not m.get("prequantized"):
            kw["quantization_config"] = _bnb(cfg)
    if fam == "exaone3.5":
        _patch_exaone(m)
    cls = transformers.AutoModelForCausalLM
    if fam == "gemma4" and m.get("multimodal_class", True):
        cls = transformers.AutoModelForImageTextToText
    model = cls.from_pretrained(m["id"], **kw)
    if fam == "gemma4":
        _gemma4_text_only(model, m.get("ple_offload", "auto"))
    return model, tok


def lora_targets(cfg: dict):
    lc = cfg["lora"]
    return lc.get("target_modules") or model_cfg(cfg).get("lora_targets") or "all-linear"
