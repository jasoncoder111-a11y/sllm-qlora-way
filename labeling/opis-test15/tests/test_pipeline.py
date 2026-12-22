"""Unit tests for the deterministic 7-stage OPIS Gold Benchmarks pipeline."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import aggregate_3ai
import build_excel
import build_qlora_dataset
import common
import prepare_s5b_input
import render_report
import s0_preprocess
import verify_quotes


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.prep_root = self.root / "preprocessed"
        self.model_dir = self.root / "models" / "gemini" / "cases" / "ROOT-001"
        self.model_dir.mkdir(parents=True, exist_ok=True)
        (self.prep_root / "ROOT-001").mkdir(parents=True, exist_ok=True)

        self.paras = [
            {
                "para_id": "ROOT-001-p001-01",
                "case_id": "ROOT-001",
                "pdf_page": 1,
                "print_page": None,
                "section": "표지",
                "header": "[ROOT-001-p001-01] (PDF 1쪽 · 인쇄 없음 · §표지)",
                "extraction_method": "pdftotext",
                "text": "보고서 번호 2025-01호(250112W2) 월성2호기 액체폐기물계통 밸브 오배열 사건조사보고서 2025.01.12",
            },
            {
                "para_id": "ROOT-001-p004-01",
                "case_id": "ROOT-001",
                "pdf_page": 4,
                "print_page": 1,
                "section": "1.1",
                "header": "[ROOT-001-p004-01] (PDF 4쪽 · 인쇄 1쪽 · §1.1)",
                "extraction_method": "pdftotext",
                "text": "2025년 1월 12일 정상운전 중 작업자가 절차서 확인 단계를 생략하고 격리밸브를 오조작하여 미량 방출이 발생하였다.",
            },
            {
                "para_id": "ROOT-001-p008-02",
                "case_id": "ROOT-001",
                "pdf_page": 8,
                "print_page": 5,
                "section": "3.2.1",
                "header": "[ROOT-001-p008-02] (PDF 8쪽 · 인쇄 5쪽 · §3.2.1)",
                "extraction_method": "pdftotext",
                "text": "조사 결과 작업전 회의에서 독립확인 절차가 누락되었고 밸브 명패 식별 체계가 미흡한 것이 원인으로 확인되었다.",
            },
        ]
        common.dump_jsonl(self.prep_root / "ROOT-001" / "paragraphs.jsonl", self.paras)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _write_valid_s1_s2(self) -> None:
        s1_raw = {
            "case_id": "ROOT-001",
            "chunk_no": 1,
            "chunk_total": 1,
            "chunk_note": "",
            "facts": [
                {
                    "n": 1,
                    "para_id": "ROOT-001-p001-01",
                    "quote": "월성2호기 액체폐기물계통 밸브 오배열 사건조사보고서",
                    "kind": "meta",
                    "actor_role": None,
                    "time_text": "2025.01.12",
                    "label": "사건명",
                },
                {
                    "n": 2,
                    "para_id": "ROOT-001-p004-01",
                    "quote": "작업자가 절차서 확인 단계를 생략하고 격리밸브를 오조작하여 미량 방출이 발생하였다.",
                    "kind": "action",
                    "actor_role": "작업자",
                    "time_text": "2025-01-12",
                    "label": "절차 생략 및 오조작",
                },
                {
                    "n": 3,
                    "para_id": "ROOT-001-p008-02",
                    "quote": "작업전 회의에서 독립확인 절차가 누락되었고 밸브 명패 식별 체계가 미흡한 것이 원인으로 확인되었다.",
                    "kind": "finding",
                    "actor_role": None,
                    "time_text": None,
                    "label": "보고서 원인 결론",
                },
            ],
        }
        common.dump_json(self.model_dir / "s1_facts.raw.json", s1_raw)
        ok_s1, _ = verify_quotes.verify_s1("ROOT-001", self.model_dir, self.prep_root)
        self.assertTrue(ok_s1)

        s2 = {
            "case_id": "ROOT-001",
            "case_meta": {
                "title": "월성2호기 액체폐기물계통 밸브 오배열 사건",
                "occurred_at": "2025-01-12",
                "plant_unit": "월성 2호기",
                "category": "비계획 방사성물질 방출",
                "operating_state": "정상운전",
                "summary": "정상운전 중 절차서 확인 생략으로 밸브를 오조작한 사건이다.",
                "meta_fact_ids": ["F-ROOT-001-001"],
            },
            "timeline": [
                {"seq": 1, "time_text": "2025-01-12", "description": "밸브 오조작 발생", "fact_ids": ["F-ROOT-001-002"]}
            ],
            "barriers": [
                {
                    "id": "B1",
                    "name": "독립확인 절차",
                    "barrier_type": "행정적 장벽",
                    "status": "failed",
                    "description": "작업전 회의에서 독립확인이 누락됨",
                    "fact_ids": ["F-ROOT-001-003"],
                }
            ],
            "causes": [
                {
                    "id": "C1",
                    "type": "direct",
                    "origin": "report_stated",
                    "statement": "절차서 확인 단계 생략 및 밸브 오조작",
                    "report_wording_fact_id": "F-ROOT-001-003",
                    "why_chain": [{"step": 1, "why": "절차 확인 생략", "fact_ids": ["F-ROOT-001-002"]}],
                    "fact_ids": ["F-ROOT-001-002"],
                },
                {
                    "id": "C2",
                    "type": "root",
                    "origin": "report_stated",
                    "statement": "독립확인 절차 누락 및 명패 식별 체계 미흡",
                    "report_wording_fact_id": "F-ROOT-001-003",
                    "why_chain": [
                        {"step": 1, "why": "작업전 회의 독립확인 누락", "fact_ids": ["F-ROOT-001-003"]},
                        {"step": 2, "why": "밸브 명패 관리 체계 미흡", "fact_ids": ["F-ROOT-001-003"]},
                    ],
                    "fact_ids": ["F-ROOT-001-003"],
                },
            ],
            "not_determined": [],
            "tech_notes": [
                {
                    "id": "T1",
                    "category": "maintenance",
                    "description": "밸브 명패 식별 체계 미흡",
                    "fact_ids": ["F-ROOT-001-003"],
                }
            ],
        }
        common.dump_json(self.model_dir / "s2_causes.json", s2)
        ok_s2, _ = verify_quotes.verify_s2("ROOT-001", self.model_dir)
        self.assertTrue(ok_s2)

    def _build_40_attrs(self, weak_codes: set[str], wrong_page_for_wp4: bool = False) -> dict:
        _, ordered_codes, _ = common.load_taxonomy()
        attrs = []
        for code in ordered_codes:
            if code in weak_codes:
                attrs.append({
                    "attribute": code,
                    "evidence": [
                        {
                            "para_id": "ROOT-001-p004-01",
                            "quote": "작업자가 절차서 확인 단계를 생략하고 격리밸브를 오조작하여 미량 방출이 발생하였다.",
                            "section": "9.9" if wrong_page_for_wp4 else "1.1",
                            "print_page": 99 if wrong_page_for_wp4 else 1,
                            "pdf_page": 99 if wrong_page_for_wp4 else 4,
                        }
                    ],
                    "evidence_level": "stated",
                    "counter_evidence": [],
                    "cause_ids": ["C1"],
                    "decision": "weak",
                    "basis": "n/a",
                    "reason": "절차서 확인 단계를 생략해 직접적인 오조작으로 이어진 사실이 원문에 명시되어 있습니다.",
                    "confidence": "high",
                })
            else:
                attrs.append({
                    "attribute": code,
                    "evidence": [],
                    "evidence_level": "none",
                    "counter_evidence": [],
                    "cause_ids": [],
                    "decision": "not_weak",
                    "basis": "not_covered",
                    "reason": "본 보고서 발췌 범위에서 해당 속성의 이탈이나 결함 정황이 확인되지 않았습니다.",
                    "confidence": "medium",
                })
        return {"case_id": "ROOT-001", "model": "gemini", "attributes": attrs}

    def test_s0_splits_and_headers(self) -> None:
        splits_path = self.root / "splits.json"
        cases = [{"queue_id": f"ROOT-{i:03d}"} for i in range(1, 39)]
        sp = s0_preprocess.ensure_fixed_splits(cases, splits_path)
        self.assertEqual(len(sp["test"]), 8)
        self.assertEqual(sum(len(v) for v in sp["folds"].values()), 30)
        self.assertEqual(len(set(sp["test"]) | set(sum(sp["folds"].values(), []))), 38)
        # Ensure idempotence (never overwritten)
        sp2 = s0_preprocess.ensure_fixed_splits(cases, splits_path)
        self.assertEqual(sp, sp2)

    def test_s1_rejects_fabricated_quote(self) -> None:
        s1_bad = {
            "case_id": "ROOT-001",
            "chunk_no": 1,
            "chunk_total": 1,
            "chunk_note": "",
            "facts": [
                {
                    "n": 1,
                    "para_id": "ROOT-001-p004-01",
                    "quote": "원문에 절대 존재하지 않는 가짜 인용문입니다.",
                    "kind": "action",
                    "actor_role": None,
                    "time_text": None,
                    "label": "오류 테스트",
                }
            ],
        }
        common.dump_json(self.model_dir / "s1_facts.raw.json", s1_bad)
        ok, res = verify_quotes.verify_s1("ROOT-001", self.model_dir, self.prep_root)
        self.assertFalse(ok)
        self.assertEqual(res["failed_quote_count"], 1)

    def test_s3b_overwrites_header_and_flags_inferred_single_para(self) -> None:
        self._write_valid_s1_s2()
        s3b = self._build_40_attrs({"WP4"}, wrong_page_for_wp4=True)
        common.dump_json(self.model_dir / "s3b_attributes.json", s3b)
        ok, s5a = verify_quotes.verify_s3b("ROOT-001", self.model_dir, self.prep_root)
        self.assertTrue(ok)
        self.assertEqual(s5a["header_overwrites"], 1)
        verified = common.load_json(self.model_dir / "s3b_attributes.verified.json")
        wp4 = [a for a in verified["attributes"] if a["attribute"] == "WP4"][0]
        self.assertEqual(wp4["evidence"][0]["pdf_page"], 4)
        self.assertEqual(wp4["evidence"][0]["print_page"], 1)
        self.assertEqual(wp4["evidence"][0]["section"], "1.1")

        # Inferred weak with only 1 para_id must fail R2
        wp4["evidence_level"] = "inferred"
        s3b_bad = dict(s3b)
        s3b_bad["attributes"] = [wp4 if a["attribute"] == "WP4" else a for a in s3b["attributes"]]
        common.dump_json(self.model_dir / "s3b_attributes.json", s3b_bad)
        ok_inf, s5a_inf = verify_quotes.verify_s3b("ROOT-001", self.model_dir, self.prep_root)
        self.assertFalse(ok_inf)
        self.assertTrue(any("inferred weak" in e for e in s5a_inf["rule_failures"]))

    def test_s5b_blind_strips_reason_and_cause_ids(self) -> None:
        self._write_valid_s1_s2()
        common.dump_json(self.model_dir / "s3b_attributes.json", self._build_40_attrs({"WP4"}))
        ok, _ = verify_quotes.verify_s3b("ROOT-001", self.model_dir, self.prep_root)
        self.assertTrue(ok)
        blind = prepare_s5b_input.build_s5b_blind_input("ROOT-001", self.model_dir, self.prep_root)
        self.assertEqual(blind["item_count"], 1)
        item = blind["items"][0]
        self.assertNotIn("reason", item)
        self.assertNotIn("cause_ids", item)

    def test_s5b_handoff_includes_counter_context_without_original_rationale(self) -> None:
        self._write_valid_s1_s2()
        assessment = self._build_40_attrs({"WP4"})
        row = next(a for a in assessment["attributes"] if a["attribute"] == "WP4")
        row["reason"] = "PRIVATE_RATIONALE_SENTINEL must never reach the reviewer"
        row["counter_evidence"] = [{
            "para_id": self.paras[0]["para_id"],
            "quote": "월성2호기 액체폐기물계통 밸브 오배열 사건조사보고서",
        }]
        common.dump_json(self.model_dir / "s3b_attributes.json", assessment)
        ok, _ = verify_quotes.verify_s3b("ROOT-001", self.model_dir, self.prep_root)
        self.assertTrue(ok)
        blind = prepare_s5b_input.build_s5b_blind_input("ROOT-001", self.model_dir, self.prep_root)
        counter = blind["items"][0]["counter_evidence"][0]
        self.assertEqual(counter["paragraph_text"], self.paras[0]["text"])
        path = prepare_s5b_input.write_handoff(self.model_dir, blind)
        handoff = path.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE_RATIONALE_SENTINEL", handoff)
        self.assertNotIn('"cause_ids"', handoff)
        self.assertIn('"auditor_mode"', handoff)
        self.assertIn(self.paras[0]["text"], handoff)

    def test_three_ai_voting_rules_and_grades(self) -> None:
        weak_row = {"decision": "weak", "basis": "n/a", "evidence": [{"quote": "q"}]}
        not_weak_ok = {"decision": "not_weak", "basis": "reviewed_ok", "evidence": []}
        insuff = {"decision": "insufficient", "basis": "not_covered", "evidence": []}
        s5a = {"gemini": True, "claude": True, "chatgpt": True}

        r2 = aggregate_3ai.adjudicate_row("ROOT-001", "WP4", {"gemini": weak_row, "claude": weak_row, "chatgpt": not_weak_ok}, s5a, {})
        self.assertEqual(r2["final_status"], "CONFIRMED_WEAK")
        self.assertEqual(r2["grade"], "B")

        r0 = aggregate_3ai.adjudicate_row("ROOT-001", "PA1", {"gemini": not_weak_ok, "claude": not_weak_ok, "chatgpt": not_weak_ok}, s5a, {})
        self.assertEqual(r0["final_status"], "CONFIRMED_NOT_WEAK")
        self.assertEqual(r0["grade"], "B")
        self.assertEqual(r0["loss_weight"], 1.0)

        r1 = aggregate_3ai.adjudicate_row("ROOT-001", "QA2", {"gemini": weak_row, "claude": not_weak_ok, "chatgpt": not_weak_ok}, s5a, {})
        self.assertEqual(r1["final_status"], "EXPERT_REVIEW")
        self.assertTrue(r1["expert_required"])

        rx = aggregate_3ai.adjudicate_row("ROOT-001", "WE1", {"gemini": insuff, "claude": insuff, "chatgpt": insuff}, s5a, {})
        self.assertEqual(rx["final_status"], "MASKED_INSUFFICIENT")
        self.assertEqual(rx["grade"], "X")
        self.assertEqual(rx["loss_weight"], 0.0)

    def test_qlora_ta_and_xlsx_generation(self) -> None:
        self._write_valid_s1_s2()
        common.dump_json(self.model_dir / "s3b_attributes.json", self._build_40_attrs({"WP4"}))
        ok, _ = verify_quotes.verify_s3b("ROOT-001", self.model_dir, self.prep_root)
        self.assertTrue(ok)
        s3b_ver = common.load_json(self.model_dir / "s3b_attributes.verified.json")
        _, _, attr_meta = common.load_taxonomy()
        ta_rows, stats = build_qlora_dataset.build_ta_examples(
            "ROOT-001", "fold_0", self.paras, s3b_ver, True, {}, {}, attr_meta
        )
        self.assertEqual(len(ta_rows), 40)
        self.assertEqual(stats["positives"], 1)
        wp4_ex = [r for r in ta_rows if r["attribute"] == "WP4"][0]
        self.assertTrue(wp4_ex["quote_within_600_chars"])
        self.assertLessEqual(wp4_ex["token_estimate"], 3072)

        # Verify minimal XLSX output structure & formula escaping
        out_xlsx = self.root / "test.xlsx"
        build_excel.write_xlsx(
            [("Sheet1", [[("=1+1", build_excel.STYLE_DEFAULT, False), ("=SUM(1,2)", build_excel.STYLE_CENTER, True)]], [20, 20], 0)],
            out_xlsx,
        )
        with zipfile.ZipFile(out_xlsx, "r") as zf:
            names = set(zf.namelist())
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            xml_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
            self.assertIsNotNone(xml_root)
            xml_txt = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("'=1+1", xml_txt)
            self.assertIn("<f>SUM(1,2)</f>", xml_txt)


if __name__ == "__main__":
    unittest.main()
