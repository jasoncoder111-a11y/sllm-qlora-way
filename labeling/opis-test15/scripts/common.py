"""Shared utilities for opis-gold-benchmarks deterministic pipeline."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
STANDARDS_DIR = REPO_ROOT / "standards"
SCHEMAS_DIR = REPO_ROOT / "schemas"
PROMPTS_DIR = REPO_ROOT / "prompts"
INDEX_DIR = REPO_ROOT / "index"
SOURCES_DIR = REPO_ROOT / "sources_local"
DATA_PREPROCESSED_DIR = REPO_ROOT / "data" / "preprocessed"
MODELS_DIR = REPO_ROOT / "models"
GOLD_DIR = REPO_ROOT / "gold"
EXPORTS_DIR = REPO_ROOT / "exports"

# Case-set switch. Default = pilot 38 cases (unchanged paths).
# OPIS_REGISTRY=drive_sources_test15.json -> holdout set "test15": index/gold/exports go to <dir>/test15/.
import os as _os
DEFAULT_REGISTRY = "drive_sources_38.json"
REGISTRY_NAME = _os.environ.get("OPIS_REGISTRY", DEFAULT_REGISTRY)
IS_HOLDOUT = REGISTRY_NAME != DEFAULT_REGISTRY
SET_NAME = REGISTRY_NAME[len("drive_sources_"):-len(".json")] if IS_HOLDOUT else "pilot38"
SET_INDEX_DIR = INDEX_DIR / SET_NAME if IS_HOLDOUT else INDEX_DIR
SET_GOLD_DIR = GOLD_DIR / SET_NAME if IS_HOLDOUT else GOLD_DIR
SET_EXPORTS_DIR = EXPORTS_DIR / SET_NAME if IS_HOLDOUT else EXPORTS_DIR
HOLDOUT_MIN_CASE_NUMBER = 101  # ROOT-101 and above are holdout (test) cases; never train on them

RARE_ATTRIBUTES = ("QA1", "CO2", "CO4", "LA8", "WE1", "WE3", "WE4", "PI4", "RC1", "RC2")
PRINCIPLE_ORDER = ("PA", "QA", "CO", "LA", "DM", "WE", "CL", "PI", "RC", "WP")

_PERSON_HONORIFIC_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,4})\s*(?:씨|과장|차장|부장|팀장|실장|처장|본부장|소장|선임|책임|주임|대리|사원|교수|박사)(?![가-힣])"
)
_ROLE_ALLOWLIST = {
    "담당자", "작업자", "운전원", "감독자", "관리자", "정비원", "안전관리자",
    "발전팀장", "정비팀장", "안전팀장", "교대팀장", "발전부장", "정비부장",
    "안전부장", "품질보증팀장", "엔지니어링팀장", "교대과장", "운전과장",
    "현장작업자", "책임자", "발주자", "계약자", "수행자", "확인자",
}


def normalize_nfc(text: str) -> str:
    """Normalize text to Unicode NFC."""
    return unicodedata.normalize("NFC", text)


def normalize_for_match(text: str) -> str:
    """Normalize to NFC and strip all whitespace for deterministic substring checks."""
    return re.sub(r"\s+", "", normalize_nfc(text))


def estimate_tokens(text: str) -> int:
    """Estimate token count conservatively for mixed Korean/English text."""
    if not text:
        return 0
    hangul_chars = sum(1 for ch in text if "\uac00" <= ch <= "\ud7a3")
    other_chars = len(text) - hangul_chars
    # Conservative approximation: ~1.5 Korean chars/token, ~3.5 ASCII/other chars/token
    est = (hangul_chars / 1.5) + (other_chars / 3.5)
    return max(1, int(round(est)))


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    """Load JSON while rejecting duplicate object keys."""
    def _reject_dup_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        obj: Dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"Duplicate JSON key '{k}' in {path}")
            obj[k] = v
        return obj

    with path.open("r", encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=_reject_dup_keys)


def dump_json(path: Path, data: Any) -> None:
    """Write deterministic formatted UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Read JSON Lines file."""
    items: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def dump_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> None:
    """Write UTF-8 JSON Lines file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_taxonomy() -> Tuple[Dict[str, Any], List[str], Dict[str, Dict[str, Any]]]:
    """Load canonical 10-principle 40-attribute taxonomy."""
    data = load_json(STANDARDS_DIR / "taxonomy.json")
    ordered_codes: List[str] = []
    by_code: Dict[str, Dict[str, Any]] = {}
    for p in data["principles"]:
        for a in p["attributes"]:
            code = a["code"]
            ordered_codes.append(code)
            by_code[code] = {
                "code": code,
                "name": a["name"],
                "definition": a["definition"],
                "principle": p["code"],
                "principle_definition": p["definition"],
                "principle_english": p["english"],
            }
    return data, ordered_codes, by_code


def load_drive_sources() -> Dict[str, Any]:
    """Load the case registry (default: canonical 38-case pilot; override with OPIS_REGISTRY)."""
    return load_json(INDEX_DIR / REGISTRY_NAME)


def is_holdout_case(case_id: str) -> bool:
    """True for holdout/test cases (ROOT-101 and above)."""
    m = re.fullmatch(r"ROOT-(\d+)", case_id)
    return bool(m) and int(m.group(1)) >= HOLDOUT_MIN_CASE_NUMBER


def load_paragraphs(case_id: str, preprocessed_root: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Load S0 paragraphs.jsonl keyed by para_id."""
    root = preprocessed_root or DATA_PREPROCESSED_DIR
    path = root / case_id / "paragraphs.jsonl"
    rows = load_jsonl(path)
    return {row["para_id"]: row for row in rows}


def detect_potential_person_names(text: str) -> List[str]:
    """Heuristically flag unmasked Korean personal names followed by titles."""
    flagged: List[str] = []
    for match in _PERSON_HONORIFIC_RE.finditer(text):
        token = match.group(1)
        if token in _ROLE_ALLOWLIST:
            continue
        if any(ch in token for ch in ("O", "○", "X", "*")):
            continue
        if len(token) in (2, 3):
            flagged.append(match.group(0))
    return sorted(set(flagged))


def sanitize_formula_cell(value: Any) -> str:
    """Prefix text starting with spreadsheet formula triggers to prevent injection."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


def validate_against_schema(data: Any, schema: Dict[str, Any], path: str = "$") -> List[str]:
    """Lightweight JSON Schema Draft 2020-12 validator using stdlib only."""
    errors: List[str] = []
    expected_type = schema.get("type")
    if expected_type is not None:
        allowed_types = expected_type if isinstance(expected_type, list) else [expected_type]
        if not _matches_any_type(data, allowed_types):
            errors.append(f"{path}: expected type {allowed_types}, got {type(data).__name__}")
            return errors

    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: value {data!r} not in enum {schema['enum']}")

    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            errors.append(f"{path}: string length {len(data)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errors.append(f"{path}: string length {len(data)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], data):
            errors.append(f"{path}: string {data!r} does not match pattern {schema['pattern']}")

    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errors.append(f"{path}: value {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            errors.append(f"{path}: value {data} > maximum {schema['maximum']}")

    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            errors.append(f"{path}: array length {len(data)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errors.append(f"{path}: array length {len(data)} > maxItems {schema['maxItems']}")
        item_schema = schema.get("items")
        if item_schema is not None:
            for idx, item in enumerate(data):
                errors.extend(validate_against_schema(item, item_schema, f"{path}[{idx}]"))

    if isinstance(data, dict):
        props = schema.get("properties", {})
        for req_key in schema.get("required", []):
            if req_key not in data:
                errors.append(f"{path}: missing required key '{req_key}'")
        if schema.get("additionalProperties") is False:
            for key in data:
                if key not in props:
                    errors.append(f"{path}: unexpected additional property '{key}'")
        for key, subschema in props.items():
            if key in data:
                errors.extend(validate_against_schema(data[key], subschema, f"{path}.{key}"))
    return errors


def _matches_any_type(value: Any, allowed: List[str]) -> bool:
    for t in allowed:
        if t == "null" and value is None:
            return True
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "array" and isinstance(value, list):
            return True
        if t == "object" and isinstance(value, dict):
            return True
    return False


def validate_file_against_schema(data: Any, schema_name: str) -> List[str]:
    """Load named schema from schemas/ and validate data."""
    schema = load_json(SCHEMAS_DIR / schema_name)
    return validate_against_schema(data, schema)


def load_effective_s5b(model_dir: Path) -> Dict[str, Dict[str, Any]]:
    """Keep the auditor's signed-off snapshot intact; apply hash-bound author responses."""
    audit_path = model_dir / 's5b_audit.json'
    if not audit_path.exists():
        return {}
    audit = load_json(audit_path)
    rows = {item['attribute']: dict(item, effective_route=item['route']) for item in audit['items']}
    response_path = model_dir / 's5b_resolution.json'
    if not response_path.exists():
        return rows
    response = load_json(response_path)
    errors = validate_file_against_schema(response, 's5b_resolution.schema.json')
    if errors:
        raise ValueError(f'{response_path}: {errors}')
    if response['audit_sha256'] != sha256_file(audit_path) or response['revised_s3b_sha256'] != sha256_file(model_dir / 's3b_attributes.verified.json'):
        raise ValueError(f'{response_path}: stale audit response hashes')
    current = {r['attribute']: r for r in load_json(model_dir / 's3b_attributes.verified.json')['attributes']}
    seen = set()
    for item in response['items']:
        code = item['attribute']
        if code in seen or code not in rows:
            raise ValueError(f'{response_path}: duplicate or unknown attribute {code}')
        seen.add(code)
        original = rows[code]
        if (item['original_decision'] != original['original_decision'] or
                item['decision'] != original['suggested_decision'] or
                item['decision'] != current[code]['decision'] or original['route'] == 'pass'):
            raise ValueError(f'{response_path}: response does not match auditor recommendation/current decision: {code}')
        original['effective_route'] = 'pass'
        original['resolution_note'] = item['reason']
    return rows
