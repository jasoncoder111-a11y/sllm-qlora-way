"""Missing submissions, abstentions, and unresolved audits are different states."""
import itertools
import sys
import json
import tempfile
import shutil
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import aggregate_3ai
import common
import build_qlora_dataset

MODELS = ['gemini', 'claude', 'chatgpt']


def row(decision):
    return dict(decision=decision, basis='reviewed_ok' if decision == 'not_weak' else 'n/a', evidence=[dict(quote='q')])


class ConsensusRegressions(unittest.TestCase):
    def test_all_27_submitted_vote_combinations(self):
        for votes in itertools.product(['weak', 'not_weak', 'insufficient'], repeat=3):
            with self.subTest(votes=votes):
                result = aggregate_3ai.adjudicate_row('ROOT-001', 'QA3', dict(zip(MODELS, map(row, votes))), dict.fromkeys(MODELS, True), {})
                w, n = votes.count('weak'), votes.count('not_weak')
                expected = ('CONFIRMED_WEAK', 'B') if w >= 2 else ('CONFIRMED_NOT_WEAK', 'B') if w == 0 and n >= 2 else ('EXPERT_REVIEW', 'C' if n == 2 else 'X') if w == 1 else ('MASKED_INSUFFICIENT', 'X')
                self.assertEqual((result['final_status'], result['grade']), expected)
                if result['grade'] not in ['A', 'B']:
                    self.assertEqual(result['loss_weight'], 0)
                    self.assertFalse(result['qlora_sft_v1_ready'])

    def test_failed_s5a_or_unresolved_audit_masks_a_majority(self):
        rows = dict.fromkeys(MODELS, row('weak'))
        for checks, audits in [(dict(gemini=False, claude=True, chatgpt=True), {}), (dict.fromkeys(MODELS, True), {'chatgpt': {'QA3': {'route': 's6_queue'}}})]:
            result = aggregate_3ai.adjudicate_row('ROOT-001', 'QA3', rows, checks, audits)
            self.assertEqual((result['grade'], result['loss_weight']), ('X', 0))
        accepted = {'chatgpt': {'QA3': {'route': 's6_queue', 'effective_route': 'pass'}}}
        self.assertEqual(aggregate_3ai.adjudicate_row('ROOT-001', 'QA3', rows, dict.fromkeys(MODELS, True), accepted)['grade'], 'B')

    def test_missing_model_is_pending_and_never_weighted(self):
        result = aggregate_3ai.adjudicate_row('ROOT-001', 'QA3', {'gemini': row('weak')}, {'gemini': True}, {})
        self.assertEqual(result['final_status'], 'PENDING_MULTI_AI')
        self.assertEqual(result['loss_weight'], 0)

    def test_c_grade_and_minority_labels_do_not_enter_ta(self):
        _, _, attrs = common.load_taxonomy()
        for cons in [dict(grade='C', final_status='EXPERT_REVIEW', qlora_sft_v1_ready=False), dict(grade='B', final_status='CONFIRMED_NOT_WEAK', qlora_sft_v1_ready=True)]:
            examples, stats = build_qlora_dataset.build_ta_examples('ROOT-001', 'test', [], dict(attributes=[dict(attribute='QA3', decision='weak')]), True, {'ROOT-001-QA3': cons}, {}, attrs)
            self.assertEqual(examples, [])
            self.assertEqual(stats['masked_insufficient'], 1)

    def test_author_response_is_hash_bound_and_not_an_expert_override(self):
        d = common.MODELS_DIR / 'chatgpt/cases/ROOT-010'
        effective = common.load_effective_s5b(d)['QA3']
        self.assertEqual(effective['route'], 's6_queue')
        self.assertEqual(effective['effective_route'], 'pass')
        self.assertTrue(effective['resolution_note'])
        with tempfile.TemporaryDirectory() as tmp:
            copied = Path(tmp)
            for name in ['s5b_audit.json', 's5b_resolution.json', 's3b_attributes.verified.json']:
                shutil.copyfile(d / name, copied / name)
            doc = json.loads((copied / 's3b_attributes.verified.json').read_text())
            doc['attributes'][0]['reason'] += ' changed'
            (copied / 's3b_attributes.verified.json').write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, 'stale audit response hashes'):
                common.load_effective_s5b(copied)


if __name__ == '__main__':
    unittest.main()
