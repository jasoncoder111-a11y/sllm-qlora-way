"""Reconcile immutable independent audits with current ChatGPT decisions and draft reports."""
from collections import Counter
from common import (MODELS_DIR, INDEX_DIR, load_json, dump_json, sha256_file,
                    validate_against_schema, SCHEMAS_DIR, load_effective_s5b)
from render_report import render_reports


def reconcile():
    progress = load_json(INDEX_DIR / 'progress.json')
    schema = load_json(SCHEMAS_DIR / 's5_verify.schema.json')['properties']['s5b_blind_audit']
    completed, resolved, unresolved = [], 0, 0
    for case in progress['cases']:
        cid = case['case_id']
        d = MODELS_DIR / 'chatgpt/cases' / cid
        audit = load_json(d / 's5b_audit.json')
        errors = validate_against_schema({k: audit.get(k) for k in ('auditor_mode', 'items')}, schema)
        if errors:
            raise ValueError((cid, errors))
        blind = load_json(d / 's5b_blind_input.json')
        if [r['attribute'] for r in audit['items']] != [r['attribute'] for r in blind['items']]:
            raise ValueError((cid, 'audit item order/count differs from frozen blind input'))
        original = {r['attribute']: r['decision'] for r in blind['items']}
        current = {r['attribute']: r['decision'] for r in load_json(d / 's3b_attributes.verified.json')['attributes']}
        effective = load_effective_s5b(d)
        for item in audit['items']:
            code = item['attribute']
            if item['original_decision'] != original[code]:
                raise ValueError((cid, code, 'original decision differs from audited snapshot'))
            if current[code] != original[code] and not effective[code].get('resolution_note'):
                raise ValueError((cid, code, 'unaudited revision without a validated author response'))
        counts = Counter(r['effective_route'] for r in effective.values())
        remaining = sum(v for k, v in counts.items() if k != 'pass')
        accepted = sum(bool(r.get('resolution_note')) for r in effective.values())
        ok, rendered = render_reports(cid, d, audit_completed=True)
        if not ok:
            raise ValueError((cid, rendered))
        p = load_json(d / 'provenance.json')
        p.update(status='S5B_AUDITED_EXPERT_APPROVAL_PENDING', approved=False, can_ship=False)
        if 'next_case' in p:
            p['next_case'] = None
        if 'limitations' in p and 'historical_limitations' not in p:
            p['historical_limitations'] = p.pop('limitations')
            p['limitations'] = ['전문가 승인·배포 승인은 미완료이며, 다른 트랙의 미해결 감사 이견과 통합표의 전문가 검토는 별도로 남아 있다.']
        p['s5b'].update(status='audited_author_response_applied' if accepted else 'audited',
                        auditor_model=audit['auditor_mode'], input_items=len(effective),
                        audit_sha256=sha256_file(d / 's5b_audit.json'),
                        original_route_counts=dict(Counter(r['route'] for r in effective.values())),
                        accepted_recommendations=accepted, unresolved_items=remaining)
        p['s4'].update(status='audited_draft_pending_expert_approval', draft=True,
                       report_rendered=True, independent_audit_completed=True, approved=False, can_ship=False,
                       renderer_sha256=sha256_file(MODELS_DIR.parent / 'scripts/render_report.py'),
                       verification=rendered,
                       files_sha256={name: sha256_file(d / name) for name in
                                     ['s4a_report_facts.json', 's4b_report_education.json', 'report.md', 'report.trace.md']})
        education = load_json(d / 's4b_report_education.json')['sections']
        groups = [education['s4_discussion']['field_questions'], education['s4_discussion']['team_scenarios'],
                  education['s5_actions']['individual'], education['s5_actions']['team_dept']]
        p['s4']['education_target_refs'] = sorted({ref for group in groups for row in group for ref in row['target_refs']})
        dump_json(d / 'provenance.json', p)
        case['models']['chatgpt'].update(status='s5b_audited_pending_expert_approval', s5b_audited=True,
                                        s4_rendered=True, s4_draft=True, s4_approved=False,
                                        approved=False, can_ship=False, audit_unresolved_items=remaining)
        case.update(approved=False, can_ship=False)
        completed.append(cid)
        resolved += accepted
        unresolved += remaining
    progress.update(approved=False, can_ship=False)
    progress['summary'].update(chatgpt_completed=len(completed), chatgpt_completed_cases=completed,
                               chatgpt_s5b_pending=0, chatgpt_s5b_audited=len(completed),
                               chatgpt_s5b_accepted_recommendations=resolved,
                               chatgpt_s5b_unresolved_items=unresolved)
    dump_json(INDEX_DIR / 'progress.json', progress)
    return dict(audited_cases=len(completed), accepted_recommendations=resolved, unresolved_items=unresolved)


if __name__ == '__main__':
    print(reconcile())
