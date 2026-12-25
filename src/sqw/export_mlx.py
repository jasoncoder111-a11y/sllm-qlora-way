"""PEFT LoRA 어댑터 → mlx-lm 어댑터 폴더(adapters.safetensors + adapter_config.json). GPU·torch 불필요.

  python -m sqw.export_mlx <peft_adapter_dir> <out_dir> [--model mlx-community/gemma-4-E4B-it-qat-4bit]

- 이름: base_model.model.model.language_model.layers.N.<mod>.lora_A.weight → language_model.model.layers.N.<mod>.lora_a
- 모양: PEFT lora_A (r, in), lora_B (out, r) / mlx-lm lora_a (in, r), lora_b (r, out) → 둘 다 전치.
- 크기: PEFT scaling = lora_alpha / r(rslora 아님) → mlx-lm lora_parameters.scale. 추론용이라 dropout 0.
지금은 Gemma 4(language_model 아래 층)만 다룬다. 다른 계열은 이름 규칙을 확인하고 추가한다.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
from safetensors.numpy import load_file, save_file

PAT = re.compile(r"^base_model\.model\.model\.language_model\.layers\.(\d+)\.(.+)\.lora_([AB])\.weight$")


def convert(tensors: dict[str, np.ndarray], cfg: dict) -> tuple[dict[str, np.ndarray], dict]:
    if cfg.get("peft_type") != "LORA" or cfg.get("use_dora") or cfg.get("use_rslora"):
        raise ValueError("일반 LoRA만 변환합니다(DoRA·rsLoRA 아님)")
    out, keys = {}, set()
    for k, v in tensors.items():
        m = PAT.match(k)
        if not m:
            raise ValueError(f"모르는 이름: {k}")
        layer, mod, ab = m.groups()
        keys.add(mod)
        out[f"language_model.model.layers.{layer}.{mod}.lora_{ab.lower()}"] = np.ascontiguousarray(v.T)
    r = int(cfg["r"])
    for k, v in out.items():
        if k.endswith("lora_a") and v.shape[1] != r or k.endswith("lora_b") and v.shape[0] != r:
            raise ValueError(f"{k}: 랭크 {r}와 모양 {v.shape}가 맞지 않음")
    mcfg = {"fine_tune_type": "lora", "num_layers": -1,
            "lora_parameters": {"rank": r, "scale": float(cfg["lora_alpha"]) / r, "dropout": 0.0, "keys": sorted(keys)}}
    return out, mcfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("peft_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--model", default="mlx-community/gemma-4-E4B-it-qat-4bit")
    a = ap.parse_args(argv)
    src, dst = Path(a.peft_dir), Path(a.out_dir)
    if dst.exists():
        raise SystemExit(f"{dst}가 이미 있습니다(덮어쓰지 않음)")
    cfg = json.loads((src / "adapter_config.json").read_text(encoding="utf-8"))
    out, mcfg = convert(load_file(str(src / "adapter_model.safetensors")), cfg)
    dst.mkdir(parents=True)
    save_file(out, str(dst / "adapters.safetensors"))
    mcfg.update(model=a.model, source_peft=str(src), source_base=cfg.get("base_model_name_or_path"))
    (dst / "adapter_config.json").write_text(json.dumps(mcfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)}개 텐서 → {dst}", mcfg["lora_parameters"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
