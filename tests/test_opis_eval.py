"""sllm-qlora-way 채점기·BM25 발췌 테스트.

파일럿 재현 테스트는 OPIS 저장소가 있을 때만 돈다: OPIS_REPO=<opis-gold-benchmarks 또는 opis-test15 경로>
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parent.parent / "projects" / "sllm-qlora-way" / "eval"
sys.path.insert(0, str(EVAL))
import opis_ta as T  # noqa: E402

from sqw.score import score_file  # noqa: E402


def _scorer():
    spec = importlib.util.spec_from_file_location("opis_scorer", EVAL / "scorer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PARAS = [
    {"para_id": "C-p001-01", "pdf_page": 1, "header": "[C-p001-01] (PDF 1쪽)", "text": "운전원은 절차서를 미소지한 상태로 밸브를 조작하였다."},
    {"para_id": "C-p001-02", "pdf_page": 1, "header": "[C-p001-02] (PDF 1쪽)", "text": "발전소는 정상 출력으로 운전 중이었다."},
    {"para_id": "C-p002-01", "pdf_page": 2, "header": "[C-p002-01] (PDF 2쪽)", "text": "교대 인수인계 시 작업 내용이 구두로만 전달되었다."},
]
SPANS = {p["para_id"]: p["text"] for p in PARAS}
IDS = list(SPANS)


def J(**kw):
    return json.dumps(kw, ensure_ascii=False)


def test_taxonomy_40():
    tax = T.load_taxonomy()
    assert len(tax) == 40 and len({a["code"] for a in tax}) == 40


def test_bm25_ranks_relevant_first_and_budget():
    idx = T.BM25Index(PARAS)
    assert idx.rank("절차서 미소지")[0][1]["para_id"] == "C-p001-01"
    text, sel = idx.excerpt("절차서", budget_tokens=10)
    assert len(sel) == 1 and text.startswith("[C-p001-01]")


def test_build_rows_shape():
    tax = T.load_taxonomy()[:2]
    lab = {tax[0]["code"]: {"vulnerable": True, "rationale": "r", "evidence": [{"span_id": "C-p001-01", "quote": "절차서를 미소지한"}], "source": "ai_consensus"}}
    rows = T.build_case_rows("C", PARAS, tax, lab)
    assert [r["id"] for r in rows] == [f"TA-C-{tax[0]['code']}", f"TA-C-{tax[1]['code']}"]
    assert rows[0]["messages"][-1]["role"] == "assistant" and len(rows[1]["messages"]) == 2
    assert rows[0]["meta"]["gold_span_in_excerpt"] is True and rows[0]["group"] == "C"


def test_drop_leaky():
    ids = ["ROOT-013-p014-01", "ROOT-013-p014-02", "ROOT-013-p032-05", "ROOT-013-p035-04", "ROOT-013-p036-01", "ROOT-027-p010-01", "ROOT-027-p010-02"]
    assert [p["para_id"] for p in T.drop_leaky([{"para_id": i} for i in ids])] == ["ROOT-013-p014-01", "ROOT-013-p036-01", "ROOT-027-p010-02"]


def test_format_errors():
    ok = J(vulnerable=True, rationale="이유", evidence=[{"span_id": "C-p001-01", "quote": "절차서를 미소지한"}])
    assert T.format_errors(ok, IDS) == []
    assert T.format_errors(J(vulnerable=False, rationale="", evidence=[]), IDS) == []
    assert "json_object" in T.format_errors("판정: " + ok, IDS)
    assert "evidence_count" in T.format_errors(J(vulnerable=True, rationale="x", evidence=[]), IDS)
    assert "evidence_not_empty" in T.format_errors(J(vulnerable=False, rationale="", evidence=[{"span_id": "C-p001-01", "quote": "a"}]), IDS)
    assert "span_id_not_in_excerpt" in T.format_errors(J(vulnerable=True, rationale="x", evidence=[{"span_id": "Z", "quote": "a"}]), IDS)
    assert "quote_too_long" in T.format_errors(J(vulnerable=True, rationale="x", evidence=[{"span_id": "C-p001-01", "quote": "가" * 201}]), IDS)
    assert "keys" in T.format_errors(J(vulnerable=False, rationale="", evidence=[], extra=1), IDS)


def test_check_quote_levels():
    assert T.check_quote("C-p001-01", "절차서를  미소지한\n상태로", SPANS) == "exact"  # 공백 정규화
    assert T.check_quote("C-p001-02", "구두로만 전달되었다", SPANS) == "moved"
    assert T.check_quote("C-p001-01", "절차서를 미소지한 상태에서 밸브를", SPANS) == "fuzzy"
    assert T.check_quote("C-p001-01", "절차서를 미소지한 상태에서 밸브를", SPANS, fuzzy=0) == "dropped"
    assert T.check_quote("C-p001-01", "전혀 다른 문장이다", SPANS) == "dropped"


def test_decision_lenient():
    assert T.decision('설명 {"vulnerable": true, "rationale": "x", "evidence": []} 끝') is True
    assert T.decision("깨진 출력") is False
    assert T.decision(J(vulnerable="true", rationale="", evidence=[])) is False


def test_scorer_metrics():
    S = _scorer()
    meta = {"excerpt_ids": IDS, "spans": SPANS}
    gold_t = J(vulnerable=True, rationale="r", evidence=[{"span_id": "C-p001-01", "quote": "절차서를 미소지한"}])
    gold_f = J(vulnerable=False, rationale="", evidence=[])
    good = gold_t
    bad_quote = J(vulnerable=True, rationale="r", evidence=[{"span_id": "C-p001-01", "quote": "없는 문장입니다만"}])
    preds = [
        {"id": "1", "group": "A", "prediction": good, "reference": gold_t, "meta": meta},       # tp
        {"id": "2", "group": "A", "prediction": bad_quote, "reference": gold_f, "meta": meta},  # fp, 인용 버림
        {"id": "3", "group": "B", "prediction": "모름", "reference": gold_t, "meta": meta},       # fn, 형식 위반
        {"id": "4", "group": "B", "prediction": gold_f, "reference": gold_f, "meta": meta},     # tn
    ]
    m = score_file(S, preds)["metrics"]
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 1, 1)
    assert m["f1"] == 0.5 and m["format_rate"] == 0.75
    assert m["cite_secured"] == 0.5 and m["quote_real_raw"] == 0.5
    assert "f1_ci95" in m


def test_scorer_cite_gold_match():
    S = _scorer()
    meta = {"excerpt_ids": IDS, "spans": SPANS}

    def ev(span, quote):
        return J(vulnerable=True, rationale="r", evidence=[{"span_id": span, "quote": quote}])

    gold = ev("C-p001-01", "절차서를 미소지한")
    other = ev("C-p001-02", "구두로만 전달되었다")
    cases = [
        (gold, gold, True),                                        # 같은 문단
        (ev("C-p001-02", "절차서를 미소지한"), gold, True),         # span_id만 틀림: 교정된 문단으로 본다
        (other, gold, False),                                      # 실재하지만 다른 문단
        (ev("C-p001-01", "전혀 다른 문장이다"), gold, False),       # 버려진 인용
        (J(vulnerable=False, rationale="", evidence=[]), gold, None),   # 미탐은 분모에서 뺀다
        (gold, J(vulnerable=False, rationale="", evidence=[]), None),   # 오탐도 뺀다
        (gold, ev("Z", "발췌 밖 문단"), None),                      # 정답 근거가 발췌에 없음
    ]
    items = [S.score_one(p, r, {"id": "x", "group": "A", "meta": meta}) for p, r, _ in cases]
    assert [i["gold_match"] for i in items] == [w for _, _, w in cases]
    m = S.aggregate(items)
    assert m["cite_gold_match"] == 0.5 and m["cite_gold_match_n"] == 4
    assert S.aggregate(items[4:])["cite_gold_match"] is None


def test_scorer_rejects_bad_reference():
    S = _scorer()
    with pytest.raises(ValueError):
        S.score_one("{}", "정답 아님", {"id": "x", "meta": {}})


OPIS_REPO = os.environ.get("OPIS_REPO")


@pytest.mark.skipif(not OPIS_REPO, reason="OPIS_REPO 미설정")
def test_reproduces_pilot_ta_negatives():
    """파일럿 T-A 비취약 예제(정답 근거 선배치 없음)의 user 메시지를 글자까지 재현해야 한다."""
    repo = Path(OPIS_REPO)
    tax = {a["code"]: a for a in T.load_taxonomy()}
    cache, n = {}, 0
    for line in open(repo / "gold" / "qlora" / "gemini_t_a.jsonl", encoding="utf-8"):
        r = json.loads(line)
        assert r["messages"][0]["content"] == T.TA_SYSTEM
        if json.loads(r["messages"][2]["content"])["vulnerable"]:
            continue
        c = r["case_id"]
        if c not in cache:
            cache[c] = T.BM25Index(T.load_paragraphs(repo / "data" / "preprocessed", c))
        exc, _ = cache[c].excerpt(T.attribute_query(tax[r["attribute"]]), T.PILOT_BUDGET_TOKENS)
        assert T.ta_user(c, tax[r["attribute"]], exc) == r["messages"][1]["content"], r["example_id"]
        n += 1
    assert n > 700
