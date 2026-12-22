"""Audit-pending reports must remain explicit drafts without changing decisions."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from common import dump_json, dump_jsonl, load_taxonomy
from render_report import render_reports


class ReportDraftTests(unittest.TestCase):
    def test_pre_audit_draft_retains_quotes_refs_and_source_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model"
            prep = root / "preprocessed"
            cid = "ROOT-001"
            pid = cid + "-p001-01"
            fid = "F-ROOT-001-001"
            quote = "필수 확인 단계가 누락되었다.\n독립 확인 기록도 없었다."
            fact = dict(fact_id=fid, para_id=pid, quote=quote, section="1", print_page=None, pdf_page=1)
            dump_jsonl(prep / cid / "paragraphs.jsonl", [dict(fact, text=quote)])
            dump_json(model / "s1_facts.verified.json", dict(facts=[fact]))
            meta = dict(title="검증용 사건", occurred_at="2000-01-01", plant_unit="가상호기")
            dump_json(model / "s2_causes.json", dict(case_meta=meta, causes=[dict(id="C1")], timeline=[], barriers=[]))
            _, codes, _ = load_taxonomy()
            rows = [dict(attribute=c, decision="weak" if c == "PA1" else "insufficient") for c in codes]
            dump_json(model / "s3b_attributes.verified.json", dict(attributes=rows))
            cited = dict(para_id=pid, quote=quote, section="1", print_page=None, pdf_page=1)
            summary = [dict(r, reason="검증용 판정 사유를 보존한다.") for r in rows]
            dump_json(model / "s4a_report_facts.json", dict(case_id=cid, sections=dict(
                s1_overview=[dict(field="title", text=meta["title"], refs=[fid])],
                s2_causes=[dict(cause_id="C1", cause_type="direct", origin="report_stated", text="검증된 원인과 인용을 연결하여 작성하는 시험용 원인 설명이다.", refs=[fid, "C1"])],
                s3_safety_culture=dict(weak_attributes=[dict(attribute="PA1", cause_ids=["C1"], quotes=[cited], analysis_text="필수 확인 단계의 누락이라는 검증된 조건과 원인의 연결을 설명하는 시험용 분석 문장이다.", refs=[fid, "C1", "A:PA1"])], insufficient_attributes=[], all_40_summary=summary))))
            questions = [dict(q_no=n, question="우리 현장의 확인 자료와 검증 경로를 어떻게 점검할 수 있을까요?", guidance="주어진 자료의 확인 범위와 미확인 사항을 구분하여 서로 비교한다.", target_refs=["C1"]) for n in range(1, 4)]
            scenarios = [dict(s_no=n, title="가상의 검토 회의", is_virtual_scenario=True, scenario_text="가상 설비에서 자료 검토 훈련을 진행한다. " * 8, discussion_prompts=["현재 자료로 무엇을 확인할 수 있는가?", "추가로 필요한 자료는 무엇인가?"], target_refs=["C1"]) for n in range(1, 3)]
            actions = [dict(who="교육 담당", cadence_or_deadline="교육 종료 전", what="확인 자료와 판단 근거를 연결한 교육용 점검 기록을 작성한다.", verification="교차검토 기록 확인", target_refs=["C1"])] * 3
            dump_json(model / "s4b_report_education.json", dict(case_id=cid, sections=dict(s4_discussion=dict(field_questions=questions, team_scenarios=scenarios), s5_actions=dict(individual=actions, team_dept=actions), s6_tech_notes=[dict(tech_note_id="T0", text="보고서에 기술적 결함 서술이 없음", refs=[])])))
            before = {p.name: p.read_bytes() for p in model.glob("*.json")}
            ok, result = render_reports(cid, model, prep, draft_before_s5b=True)
            self.assertTrue(ok, result)
            self.assertFalse(render_reports(cid, model, prep, audit_completed=True)[0])
            report = (model / "report.md").read_text()
            trace = (model / "report.trace.md").read_text()
            for text in [report, trace]:
                self.assertIn("S5b 감사 전 초안", text)
                self.assertIn("approved=false", text)
                self.assertIn("can_ship=false", text)
                self.assertIn("  > " + quote.replace("\n", "\n  > "), text)
            self.assertIn("[근거: A:PA1]", trace)
            self.assertIn("### " + fid, trace)
            for name, data in before.items():
                self.assertEqual(data, (model / name).read_bytes())
            first_render = {name: (model / name).read_bytes() for name in ["report.md", "report.trace.md"]}
            self.assertTrue(render_reports(cid, model, prep, draft_before_s5b=True)[0])
            for name, data in first_render.items():
                self.assertEqual(data, (model / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
