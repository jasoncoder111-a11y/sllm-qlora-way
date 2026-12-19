import json

from sqw import runstate
from sqw.data import validate
from sqw.leakage import check
from sqw.score import mean_agg, score_file
from sqw.split import split_groups


def ex(i, group, q, a="A"):
    return {"id": str(i), "group": group, "messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]}


def test_validate_catches_errors():
    rows = [ex(1, "g", "q"), ex(1, "g", "q"), {"id": "3", "group": "g", "messages": [{"role": "user", "content": "x"}]}]
    errs = validate(rows)
    assert any("중복" in e for e in errs) and any("2개 이상" in e for e in errs)
    assert validate([ex(1, "g", "q")]) == []


def test_split_is_group_disjoint_and_deterministic():
    groups = [f"g{i}" for i in range(50)]
    a = split_groups(groups, {"train": 0.8, "valid": 0.1, "test": 0.1}, seed=1)
    b = split_groups(groups, {"train": 0.8, "valid": 0.1, "test": 0.1}, seed=1)
    assert a == b
    assert sum(len(v) for v in a.values()) == 50
    assert not set(a["train"]) & set(a["test"])


def test_leakage_flags_group_and_near_dup():
    train = [ex(i, f"g{i}", f"원자로 냉각재 펌프 {i}번 정지 사건의 원인 분석 보고서 본문 내용입니다 {i}") for i in range(10)]
    test = [ex(100, "g3", "다른 내용"), ex(101, "gx", train[5]["messages"][0]["content"]), ex(102, "gy", "완전히 새로운 질문")]
    res = check(train, test)
    assert res["group_overlap"] == ["g3"]
    assert ("101", "5") in [tuple(x) for x in res["exact_dup"]]
    assert not res["ok"]


def test_mean_agg():
    assert mean_agg([{"a": True}, {"a": False}]) == {"a": 0.5}


def test_last_checkpoint_skips_incomplete(tmp_path):
    ck = tmp_path / "checkpoints"
    (ck / "checkpoint-10").mkdir(parents=True)
    (ck / "checkpoint-10" / "trainer_state.json").write_text("{}")
    (ck / "checkpoint-20").mkdir()  # 저장 도중 끊긴 폴더
    assert runstate.last_checkpoint(tmp_path).name == "checkpoint-10"
    runstate.write_status(tmp_path, state="running", step=10)
    assert json.loads((tmp_path / "status.json").read_text())["step"] == 10


def test_model_presets_merge():
    from pathlib import Path

    from sqw.config import load_config
    from sqw.models import chat_kwargs, lora_targets, model_cfg

    root = Path(__file__).resolve().parents[1] / "projects" / "_template" / "runs"
    q = load_config(root / "b0-qwen3-8b.yaml")
    assert model_cfg(q)["family"] == "qwen3" and chat_kwargs(q) == {"enable_thinking": False}
    assert q["lora"]["r"] == 16 and "o_proj" in lora_targets(q)
    e = load_config(root / "b0-exaone3.5-7.8b.yaml")
    assert not model_cfg(e)["trust_remote_code"] and model_cfg(e)["revision"].startswith("553ea250")
    assert "o_proj" in lora_targets(e) and "out_proj" not in lora_targets(e)  # Llama 이름
    g = load_config(root / "b0-gemma4-e4b.yaml")
    assert "language_model" in lora_targets(g)


def test_score_by_meta_and_efficiency():
    class S:
        @staticmethod
        def score_one(pred, ref, row):
            return {"exact": pred == ref}

    preds = [
        {"id": "1", "prediction": "A", "reference": "A", "sec": 1.0, "new_tokens": 10, "meta": {"category": "x"}},
        {"id": "2", "prediction": "B", "reference": "A", "sec": 3.0, "new_tokens": 30, "meta": {"category": "y"}},
        {"id": "3", "prediction": "A", "reference": "A", "sec": 2.0, "new_tokens": 20},
    ]
    res = score_file(S, preds, by="category")
    assert res["metrics"]["exact"] == round(2 / 3, 4)
    assert res["efficiency"]["sec_mean"] == 2.0 and res["efficiency"]["new_tokens_p95"] == 30.0
    assert res["by_category"]["y"] == {"n": 1, "exact": 0.0}
    assert res["by_category"]["(없음)"]["n"] == 1
