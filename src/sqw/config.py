"""설정 로더. run 설정은 `extends`(문자열 또는 목록)로 base 설정과 모델 프리셋을 상속하고 일부만 덮어쓴다."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | Path) -> dict[str, Any]:
    """YAML을 읽고 `extends` 체인을 따라 병합한다. 상대 경로는 해당 파일 기준."""
    path = Path(path).resolve()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    parents = cfg.pop("extends", None) or []
    if isinstance(parents, str):
        parents = [parents]
    base: dict = {}
    for parent in parents:  # 앞에서부터 병합, 마지막이 이김. 이 파일 내용이 최종
        base = _merge(base, load_config(path.parent / parent))
    cfg = _merge(base, cfg)
    cfg.setdefault("_source", str(path))
    return cfg


def resolve(cfg: dict, key: str, root: str | Path) -> Path:
    """cfg["data"][key] 같은 데이터 경로를 프로젝트 루트 기준 절대 경로로 바꾼다."""
    p = Path(cfg["data"][key])
    return p if p.is_absolute() else Path(root) / p
