"""sqw.predict_prob의 GPU 없는 부분: 판정 토큰 id, p_cut, 그리고 문턱값 도구."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("torch")
from sqw.predict_prob import choice_ids, p_cut  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class Tok:
    """공백 단위로 자르는 가짜 토크나이저: ' true'는 한 토큰."""
    def __init__(self):
        self.v = {}

    def __call__(self, s, add_special_tokens=False):
        import re
        return {"input_ids": [self.v.setdefault(w, len(self.v)) for w in re.findall(r" ?[^ ]+", s)]}


def test_choice_ids_single_token():
    t = Tok()
    p, n = choice_ids(t, '{"vulnerable":', " true", " false")
    assert p != n


def test_choice_ids_rejects_multi_token():
    with pytest.raises(ValueError):
        choice_ids(Tok(), '{"vulnerable":', " very true", " false")


def test_p_cut():
    probs = {"a": 0.9, "b": 0.5, "c": 0.1, "d": 0.01}
    assert p_cut(probs, {"a", "b", "c"}, 0.02) == 0.02       # 생성 대상 다 있음
    assert p_cut(probs, {"a"}, 0.02) == 0.9                  # b부터 빠짐
    assert p_cut(probs, set(), 0.02) is None


def test_threshold_tool(tmp_path):
    neg = '{"vulnerable": false, "rationale": "", "evidence": []}'
    pos_txt = '{"vulnerable": true, "rationale": "r", "evidence": [{"span_id": "S1", "quote": "abc"}]}'
    ref_t = pos_txt
    meta = {"excerpt_ids": ["S1"], "spans": {"S1": "xx abc yy"}}
    rows = [("a", "G1", 0.9, ref_t), ("b", "G1", 0.4, ref_t), ("c", "G2", 0.3, neg), ("d", "G2", 0.6, ref_t), ("e", "G2", 0.01, neg)]
    with open(tmp_path / "valid_prob.jsonl", "w") as f, open(tmp_path / "valid_pos.jsonl", "w") as g:
        for i, grp, p, ref in rows:
            f.write(json.dumps({"id": i, "group": grp, "p_pos": p, "reference": ref, "meta": meta}) + "\n")
            if p >= 0.02:
                g.write(json.dumps({"id": i, "p_pos": p, "prediction": pos_txt}) + "\n")
    out = tmp_path / "curve.json"
    subprocess.run([sys.executable, str(ROOT / "projects/sllm-qlora-way/eval/threshold.py"), str(tmp_path),
                    "--negative_output", neg, "--curve", str(out), "--pred_out", str(tmp_path / "pred.jsonl")],
                   check=True, capture_output=True)
    res = json.loads(out.read_text())
    assert res["threshold"] == 0.4 and res["chosen"]["f1"] == 1.0   # 0.4: 양성 3개 모두, c(0.3) 제외
    assert res["at_0.5"]["tp"] == 2 and res["auc"] == 1.0
    assert res["t_floor"] == 0.01   # e(0.01)는 양성 답이 없어 그 위로만


def test_oversample():
    from sqw.train import oversample
    rows = [{"messages": [{"role": "assistant", "content": '{"vulnerable": true}'}]},
            {"messages": [{"role": "assistant", "content": '{"vulnerable": false}'}]}]
    assert oversample(rows, None) == rows
    out = oversample(rows, {"match": '"vulnerable": true', "factor": 3})
    assert len(out) == 4 and sum('true' in r["messages"][-1]["content"] for r in out) == 3


def test_mlx_helpers_match():
    from sqw import predict_prob_mlx as M
    probs = {"a": 0.9, "b": 0.5, "c": 0.1, "d": 0.01}
    for g in ({"a", "b", "c"}, {"a"}, set()):
        assert M.p_cut(probs, g, 0.02) == p_cut(probs, g, 0.02)


def test_export_mlx():
    import numpy as np
    from sqw.export_mlx import convert
    t = {"base_model.model.model.language_model.layers.3.self_attn.q_proj.lora_A.weight": np.ones((4, 10), np.float32),
         "base_model.model.model.language_model.layers.3.self_attn.q_proj.lora_B.weight": np.ones((6, 4), np.float32)}
    out, cfg = convert(t, {"peft_type": "LORA", "r": 4, "lora_alpha": 8})
    assert out["language_model.model.layers.3.self_attn.q_proj.lora_a"].shape == (10, 4)
    assert out["language_model.model.layers.3.self_attn.q_proj.lora_b"].shape == (4, 6)
    assert cfg["lora_parameters"]["scale"] == 2.0 and cfg["lora_parameters"]["keys"] == ["self_attn.q_proj"]
