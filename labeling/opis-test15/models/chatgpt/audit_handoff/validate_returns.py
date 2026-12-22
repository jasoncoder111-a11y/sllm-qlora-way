#!/usr/bin/env python3
"""Read-only validation of returned S5b JSON against its frozen input snapshot."""
import argparse
import hashlib
import json
from pathlib import Path


def read_json(path):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('중복 JSON 키: ' + key)
            result[key] = value
        return result
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_keys)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_schema(value, schema, where='$'):
    errors = []
    typ = schema.get('type')
    matches = {
        'object': isinstance(value, dict),
        'array': isinstance(value, list),
        'string': isinstance(value, str),
        'boolean': isinstance(value, bool),
    }
    if typ not in matches or not matches[typ]:
        return [f'{where}: {typ} 형식이 필요합니다.']
    if 'enum' in schema and value not in schema['enum']:
        errors.append(f'{where}: 허용값이 아닙니다: {value!r}')
    if typ == 'object':
        properties = schema.get('properties', {})
        for key in schema.get('required', []):
            if key not in value:
                errors.append(f'{where}.{key}: 필수 필드 누락')
        if schema.get('additionalProperties') is False:
            for key in value.keys() - properties.keys():
                errors.append(f'{where}.{key}: 허용되지 않은 필드')
        for key in value.keys() & properties.keys():
            errors.extend(check_schema(value[key], properties[key], where + '.' + key))
    elif typ == 'array':
        for index, item in enumerate(value):
            errors.extend(check_schema(item, schema['items'], f'{where}[{index}]'))
    elif typ == 'string' and len(value.strip()) < schema.get('minLength', 0):
        errors.append(f'{where}: 내용이 너무 짧습니다.')
    return errors


def validate_package(base, results_dir, require_all=False):
    manifest = read_json(base / 'manifest.json')
    integrity_errors = [f'패키지 파일이 전달 스냅샷과 다릅니다: {name}'
                        for name, expected in manifest.get('files_sha256', {}).items()
                        if not (base / name).is_file() or digest(base / name) != expected]
    if integrity_errors:
        return integrity_errors, [], []
    schema = read_json(base / 'output_schema.json')
    errors, missing, accepted = [], [], []
    known_files = {Path(c['result_file']).name for c in manifest['cases']}
    if not results_dir.is_dir():
        return [f'결과 폴더가 없습니다: {results_dir}'], [], []
    for path in sorted(results_dir.glob('*.json')):
        if path.name not in known_files:
            errors.append(f'{path.name}: 예정된 사건·파일명이 아닙니다.')
    for case in manifest['cases']:
        cid = case['case_id']
        try:
            input_path = base / case['input_file']
            if digest(input_path) != case['input_sha256']:
                errors.append(f'{cid}: 블라인드 입력이 전달 스냅샷과 다릅니다.')
                continue
            inp = read_json(input_path)
            path = results_dir / Path(case['result_file']).name
            if not path.exists():
                missing.append(cid)
                continue
            result = read_json(path)
            case_errors = check_schema(result, schema)
            if not case_errors:
                wanted = [r['attribute'] for r in inp['items']]
                got = [r['attribute'] for r in result['items']]
                if got != wanted:
                    case_errors.append('속성 누락·중복·순서 불일치: 입력 순서와 정확히 같아야 합니다.')
                originals = {r['attribute']: r['decision'] for r in inp['items']}
                for row in result['items']:
                    if row['attribute'] in originals and row['original_decision'] != originals[row['attribute']]:
                        case_errors.append(f"{row['attribute']}: original_decision이 입력과 다릅니다.")
                    if row['route'] == 'pass' and row['suggested_decision'] != row['original_decision']:
                        case_errors.append(f"{row['attribute']}: pass인데 변경 판정을 제안했습니다. route를 재확인하세요.")
                mode = result['auditor_mode'].lower()
                if not any(name in mode for name in ['claude', '클로드', 'gemini', '제미나이']):
                    case_errors.append('auditor_mode에 실제 감사 모델명(Claude/Gemini)이 필요합니다.')
                if not any(word in mode for word in ['independent', 'blind', '독립', '블라인드']):
                    case_errors.append('auditor_mode에 독립 블라인드 감사임을 기록하세요.')
            errors.extend(f'{cid}: {error}' for error in case_errors)
            if not case_errors:
                accepted.append(cid)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            errors.append(f'{cid}: 파일을 읽거나 검사할 수 없습니다: {exc}')
    if require_all and missing:
        errors.append(f'전체 반환 필요: {len(missing)}건이 아직 없습니다.')
    return errors, missing, accepted


def main():
    parser = argparse.ArgumentParser(description='S5b 반환 파일을 읽기 전용으로 확인합니다.')
    parser.add_argument('--results-dir', type=Path)
    parser.add_argument('--require-all', action='store_true')
    args = parser.parse_args()
    base = Path(__file__).resolve().parent
    try:
        errors, missing, accepted = validate_package(base, args.results_dir or base / 'results', args.require_all)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f'패키지 확인 오류: {exc}')
        return 1
    print(f'구조·입력 일치 확인: {len(accepted)}건 / 아직 없는 결과: {len(missing)}건 / 오류: {len(errors)}건')
    if missing:
        print('미반환: ' + ', '.join(missing))
    for error in errors:
        print('오류: ' + error)
    print('이 검사는 감사 내용의 타당성이나 실제 독립성을 보증하지 않습니다. 승인·배포 상태는 false이며 정본 파일은 변경하지 않았습니다.')
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
