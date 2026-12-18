import json

from sqw import runstate
from sqw.data import validate
from sqw.leakage import check
from sqw.score import mean_agg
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
