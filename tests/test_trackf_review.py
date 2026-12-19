"""트랙 F 검수 도구의 인용 처리 테스트 (API 호출 없음)."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
P = Path(__file__).resolve().parent.parent / "projects" / "sllm-qlora-way" / "eval" / "trackf_api" / "review.py"
spec = importlib.util.spec_from_file_location("trackf_review", P)
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

TEXT = ("앞 문장이다. 시험주관자부서에서 수행자 및 독립확인자 서\n명란에 모두 서명한 것으로 확인되어, 의사소\n"
        "통이 미흡하였다. 뒤 문장이다.\n- 글머리표 항목")


def test_flow_joins_but_keeps_source_findable():
    f = R.flow(TEXT)
    assert "독립확인자 서 명란에 모두" in f and "\n- 글머리표" in f
    assert R.locate("독립확인자 서 명란에 모두", TEXT) == "독립확인자 서\n명란에 모두"


def test_widen_to_sentence():
    q = R.widen("시험주관자부서에서 수행자 및 독립확인자 서", TEXT)
    assert q.startswith("시험주관자부서에서") and q.endswith("미흡하였다.") and q in TEXT
    assert R.widen(q, TEXT) == q
    assert R.widen("원문에 없음", TEXT) == "원문에 없음"


def test_widen_long_sentence_completes_word_only():
    t = "가나다 " * 60 + "독립확인자 서\n명란에 모두 " + "라마바 " * 60 + "끝."
    assert R.widen("독립확인자 서", t) == "독립확인자 서\n명란에"
