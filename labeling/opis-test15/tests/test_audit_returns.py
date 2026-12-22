"""Returned audits must match the frozen blind input before any later import."""
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('validate_returns', ROOT / 'models/chatgpt/audit_handoff/validate_returns.py')
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)


class AuditReturnTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        (self.base / 'results').mkdir()
        (self.base / 'inputs').mkdir()
        self.input = dict(items=[dict(attribute='PA1', decision='insufficient'), dict(attribute='QA1', decision='weak')])
        self.write('inputs/ROOT-001.json', self.input)
        schema = json.loads((ROOT / 'schemas/s5_verify.schema.json').read_text())['properties']['s5b_blind_audit']
        self.write('output_schema.json', schema)
        self.write('manifest.json', dict(cases=[dict(case_id='ROOT-001', input_file='inputs/ROOT-001.json', result_file='results/ROOT-001.s5b_audit.json', input_sha256=validator.digest(self.base / 'inputs/ROOT-001.json'))]))
        self.result = dict(auditor_mode='Claude independent blind audit', items=[dict(attribute=r['attribute'], original_decision=r['decision'], support_level='unsupported' if r['decision']=='insufficient' else 'supports', overreach=False, outcome_as_cause=False, suggested_decision=r['decision'], route='pass', audit_note='검증 전용 합성 결과이며 실제 감사가 아니다.') for r in self.input['items']])

    def write(self, name, value):
        (self.base / name).write_text(json.dumps(value, ensure_ascii=False))

    def check(self, result=None, require_all=False):
        if result is not None:
            self.write('results/ROOT-001.s5b_audit.json', result)
        return validator.validate_package(self.base, self.base / 'results', require_all)

    def test_valid_and_missing_are_distinguished_without_writes(self):
        errors, missing, accepted = self.check()
        self.assertEqual((errors, missing, accepted), ([], ['ROOT-001'], []))
        self.assertTrue(self.check(require_all=True)[0])
        self.assertEqual(self.check(self.result), ([], [], ['ROOT-001']))
        before = {p: p.read_bytes() for p in self.base.rglob('*.json')}
        self.check()
        self.assertEqual(before, {p: p.read_bytes() for p in self.base.rglob('*.json')})

    def test_wrong_order_duplicates_and_changed_original_are_rejected(self):
        for transform in [lambda x: x['items'].reverse(), lambda x: x['items'].append(copy.deepcopy(x['items'][0])), lambda x: x['items'][0].update(original_decision='weak')]:
            result = copy.deepcopy(self.result)
            transform(result)
            self.assertTrue(self.check(result)[0])

    def test_invalid_shape_self_auditor_and_inconsistent_pass_are_rejected(self):
        for transform in [lambda x: x.update(approved=True), lambda x: x.update(auditor_mode='ChatGPT self audit'), lambda x: x['items'][0].update(suggested_decision='weak')]:
            result = copy.deepcopy(self.result)
            transform(result)
            self.assertTrue(self.check(result)[0])

    def test_changed_input_and_changed_schema_are_rejected(self):
        self.write('inputs/ROOT-001.json', dict(items=[]))
        self.assertTrue(self.check(self.result)[0])
        manifest = json.loads((self.base / 'manifest.json').read_text())
        manifest['files_sha256'] = {'output_schema.json': validator.digest(self.base / 'output_schema.json')}
        self.write('manifest.json', manifest)
        self.write('output_schema.json', {})
        self.assertTrue(self.check()[0])

    def test_duplicate_json_keys_are_rejected(self):
        path = self.base / 'results/ROOT-001.s5b_audit.json'
        path.write_text('{"auditor_mode":"Claude", "auditor_mode":"Gemini", "items":[]}')
        self.assertTrue(self.check()[0])


if __name__ == '__main__':
    unittest.main()
