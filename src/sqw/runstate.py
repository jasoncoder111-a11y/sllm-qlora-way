"""run 폴더 상태 기록. Colab 세션이 끊겨도 Drive의 run 폴더만 보면 어디까지 했는지 알 수 있게 한다.

run 폴더 구조 (Drive):
  <run_dir>/
    config.resolved.yaml   학습 시작 시 확정된 설정
    status.json            state, step, max_steps, best, updated_at, sessions
    checkpoints/checkpoint-<step>/   재개용 (save_total_limit개만 유지)
    adapter/               최종 LoRA 어댑터
    logs/train_log.jsonl   step별 loss/lr/eval_loss
    predictions/<split>.jsonl  추론 결과 (채점은 로컬에서)
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def read_status(run_dir: str | Path) -> dict:
    p = Path(run_dir) / "status.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def write_status(run_dir: str | Path, **fields) -> dict:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    st = read_status(run_dir)
    st.update(fields, updated_at=now())
    tmp = run_dir / "status.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, run_dir / "status.json")
    return st


def last_checkpoint(run_dir: str | Path) -> Path | None:
    """trainer_state.json까지 저장이 끝난 가장 최근 체크포인트. 저장 중 끊긴 폴더는 건너뛴다."""
    ck = Path(run_dir) / "checkpoints"
    if not ck.is_dir():
        return None
    done = []
    for d in ck.iterdir():
        m = re.fullmatch(r"checkpoint-(\d+)", d.name)
        if m and (d / "trainer_state.json").exists():
            done.append((int(m.group(1)), d))
    return max(done)[1] if done else None


def append_log(run_dir: str | Path, record: dict) -> None:
    p = Path(run_dir) / "logs" / "train_log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
