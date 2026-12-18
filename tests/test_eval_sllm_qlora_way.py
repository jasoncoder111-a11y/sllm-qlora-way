"""projects/sllm-qlora-way 채점기·BM25 발췌·평가셋 생성 테스트."""
import importlib.util
import json
import sys
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1] / "projects" / "sllm-qlora-way" / "eval"
sys.path.insert(0, str(EVAL))

import excerpt  # noqa: E402
from build_eval import build, load_taxonomy  # noqa: E402
from sqw.score import score_file  # noqa: E402


def _scorer():
    spec = importlib.util.spec_from_file_location("p_scorer", EVAL / "scorer.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _paras(cid="ROOT-901"):
    texts = [
        "현장운전원은 경험을 토대로 숙달된 것으로 판단하여 절차서를 미소지한 상태로 운전업무를 수행하였음.",
        "주제어실 운전원은 경보 발생 후 즉시 보고하였다.",
        "정비원은 작업 전 위험성 평가를 수행하였다.",
    ] + [f"설비 일반 현황 설명 문단 {i}번이며 사건과 관계없는 기술 내용이다." for i in range(40)]
    return [{"para_id": f"{cid}-p{i:03d}-01", "pdf_page": i + 1, "header": f"[{cid}-p{i:03d}-01] (PDF {i + 1}쪽)",
             "text": t} for i, t in enumerate(texts)]


def test_taxonomy_has_40_attributes():
    tax = load_taxonomy()
    assert len(tax) == 40 and tax["PA1"]["principle"] == "PA"


def test_serve_does_not_force_gold_but_oracle_does():
    tax, paras = load_taxonomy(), _paras()
    gold = [paras[-1]["para_id"]]  # BM25로는 맨 앞에 오지 않을 문단
    _, serve, _ = excerpt.build_prompt("ROOT-901", tax["PA1"], paras, "serve", gold)
    _, oracle, _ = excerpt.build_prompt("ROOT-901", tax["PA1"], paras, "oracle", gold)
    assert oracle[0]["para_id"] == gold[0]
    assert serve[0]["para_id"] != gold[0]


def test_serve_excerpt_independent_of_label():
    """serve 입력은 정답(근거·라벨)과 무관해야 한다."""
    tax, paras = load_taxonomy(), _paras()
    a = excerpt.build_prompt("ROOT-901", tax["PA1"], paras, "serve", [paras[0]["para_id"]])[0]
    b = excerpt.build_prompt("ROOT-901", tax["PA1"], paras, "serve", None)[0]
    assert a == b


def test_bm25_ranks_relevant_paragraph_first():
    ranked = excerpt.rank_bm25("절차서 미소지 운전", _paras())
    assert ranked[0][1]["para_id"].endswith("p000-01")


def _labels(cid="ROOT-901"):
    q = "절차서를 미소지한 상태로"
    return [
        {"case_id": cid, "attribute": "PA1", "vulnerable": True, "rationale": "절차서 미소지",
         "evidence": [{"span_id": f"{cid}-p000-01", "quote": q}], "source": "ai_consensus", "generator": "3ai"},
        {"case_id": cid, "attribute": "PA2", "vulnerable": False, "rationale": "", "evidence": [],
         "source": "human", "generator": "human"},
        {"case_id": cid, "attribute": "PA3", "vulnerable": None, "rationale": "", "evidence": [],
         "source": "ai_consensus", "generator": "3ai"},
    ]


def test_build_masks_null_and_validates(tmp_path):
    d = tmp_path / "ROOT-901"
    d.mkdir()
    (d / "paragraphs.jsonl").write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in _paras()))
    rows, st = build(_labels(), tmp_path, "serve", load_taxonomy())
    assert st["errors"] == [] and st["n"] == 2 and st["masked"] == 1 and st["positives"] == 1
    assert rows[0]["group"] == "ROOT-901" and rows[0]["meta"]["category"] == "PA"
    bad = _labels()
    bad[0]["evidence"][0]["quote"] = "원문에 없는 문장"
    _, st2 = build(bad, tmp_path, "serve", load_taxonomy())
    assert any("원문에 없음" in e for e in st2["errors"])


def _pred(row, obj):
    return {"id": row["id"], "group": row["group"], "prediction": json.dumps(obj, ensure_ascii=False),
            "reference": row["messages"][-1]["content"], "meta": row["meta"]}


def test_scorer_f1_format_quotes(tmp_path):
    d = tmp_path / "ROOT-901"
    d.mkdir()
    (d / "paragraphs.jsonl").write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in _paras()))
    rows, _ = build(_labels(), tmp_path, "serve", load_taxonomy())
    pos, neg = rows
    sid = "ROOT-901-p000-01"
    preds = [
        _pred(pos, {"vulnerable": True, "rationale": "x", "evidence": [{"span_id": sid, "quote": "절차서를  미소지한 상태로"}]}),
        _pred(neg, {"vulnerable": True, "rationale": "y", "evidence": [{"span_id": sid, "quote": "지어낸 인용 문장입니다"}]}),
    ]
    res = score_file(_scorer(), preds, by="category")
    m = res["metrics"]
    assert m["precision"] == 0.5 and m["recall"] == 1.0 and round(m["f1"], 4) == 0.6667
    assert m["quote_secure_rate"] == 0.5 and m["raw_quote_valid_rate"] == 0.5
    assert m["format_rate"] == 1.0
    assert "PA" in res["by_category"]


def test_scorer_unparseable_counts_as_false_and_format_fail():
    s = _scorer()
    ref = json.dumps({"vulnerable": True, "rationale": "r", "evidence": []})
    out = s.score_one("모르겠습니다", ref, {"group": "c", "meta": {"spans": {}}})
    assert out["pred"] is False and out["format_ok"] is False and out["gold"] is True


def test_quote_fuzzy_threshold():
    s = _scorer()
    text = "현장운전원은 경험을 토대로 숙달된 것으로 판단하여 절차서를 미소지한 상태로 운전업무를 수행하였음."
    assert s.quote_ok("절차서를 미소지한 상태로", text)
    assert s.quote_ok("절차서를 미소지한 상태에서", text)  # 한 글자 차이는 0.80 이상
    assert not s.quote_ok("경보 발생 후 즉시 보고하였다", text)
    assert not s.quote_ok("절차서를 미소지한 상태로", None)  # 발췌에 없는 span


def test_quote_span_id_correction():
    s = _scorer()
    spans = {"A": "주제어실 운전원은 경보 발생 후 즉시 보고하였다.", "B": "정비원은 작업 전 위험성 평가를 수행하였다."}
    assert s._quote_valid({"span_id": "A", "quote": "위험성 평가를 수행하였다"}, spans)  # 실제는 B
    assert not s._quote_valid({"span_id": "A", "quote": "발췌에 없는 문장이다"}, spans)
