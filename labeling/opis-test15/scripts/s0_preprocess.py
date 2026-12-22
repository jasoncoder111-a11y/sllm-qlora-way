"""S0 Deterministic Preprocessing: PDF verification, OCR fallback, paragraphs, chunks, and fixed splits."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    DATA_PREPROCESSED_DIR,
    INDEX_DIR,
    SET_INDEX_DIR,
    SOURCES_DIR,
    dump_json,
    dump_jsonl,
    estimate_tokens,
    load_drive_sources,
    load_json,
    normalize_nfc,
    sha256_file,
)
from download_drive_pdfs import get_pdf_page_count

_PRINT_PAGE_FOOTER_RE = re.compile(r"^[-–—\s]*([0-9]{1,3})[-–—\s]*$")
_ROMAN_FOOTER_RE = re.compile(r"^[-–—\s]*([ivxIVX]{1,6})[-–—\s]*$")
_SECTION_HEADING_RE = re.compile(
    r"^(?:"
    r"([1-9][0-9]?(?:\.[0-9]+){0,4})\s+[^\d\s].{1,80}"
    r"|(사건\s*요약|결\s*론|붙\s*임\s*[0-9]+(?:\s*[:.\-]\s*.*)?)"
    r")$"
)


def hangul_ratio(text: str) -> float:
    """Compute proportion of Hangul syllables among non-whitespace characters."""
    stripped = re.sub(r"\s+", "", text)
    if not stripped:
        return 0.0
    hangul = sum(1 for ch in stripped if "\uac00" <= ch <= "\ud7a3")
    return hangul / len(stripped)


def extract_page_pdftotext(pdf_path: Path, page_num: int) -> str:
    """Extract raw text for a single 1-indexed PDF page via pdftotext."""
    res = subprocess.run(
        ["pdftotext", "-f", str(page_num), "-l", str(page_num), "-enc", "UTF-8", str(pdf_path), "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return ""
    return normalize_nfc(res.stdout)


def ocr_page_tesseract(pdf_path: Path, page_num: int, dpi: int = 250) -> str:
    """Render a PDF page to PNG via pdftoppm and run Korean+English Tesseract OCR."""
    with tempfile.TemporaryDirectory() as tmpdir:
        prefix = Path(tmpdir) / "page"
        ppm_res = subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page_num), "-l", str(page_num), str(pdf_path), str(prefix)],
            capture_output=True,
            text=True,
            check=False,
        )
        if ppm_res.returncode != 0:
            return ""
        imgs = sorted(Path(tmpdir).glob("page*.png"))
        if not imgs:
            return ""
        ocr_res = subprocess.run(
            ["tesseract", str(imgs[0]), "stdout", "-l", "kor+eng", "--psm", "6"],
            capture_output=True,
            text=True,
            check=False,
        )
        if ocr_res.returncode != 0:
            return ""
        return normalize_nfc(ocr_res.stdout)


# Cases whose embedded text layer is unreliable even though it passes the Hangul-ratio check.
# Every page of these cases is OCR'd; the reason is recorded in meta.json for traceability.
FORCE_OCR_CASES: Dict[str, str] = {
    "ROOT-018": "pdftotext drops digit glyphs (times, values) from body text; full-page OCR recovers them",
}


def needs_ocr_fallback(text: str) -> bool:
    """Determine whether extracted page text is too sparse or garbled and needs OCR."""
    compact = re.sub(r"\s+", "", text)
    if len(compact) < 60:
        return True
    ratio = hangul_ratio(compact)
    # Korean reports should normally have >= 15% Hangul syllables once text is extracted cleanly
    return ratio < 0.15


def detect_printed_page_number(lines: List[str]) -> Optional[int]:
    """Detect printed page number from the top/bottom lines of a page."""
    candidates = lines[-3:] + lines[:2]
    for raw in reversed(candidates):
        s = raw.strip()
        m = _PRINT_PAGE_FOOTER_RE.match(s)
        if m:
            val = int(m.group(1))
            if 1 <= val <= 300:
                return val
    return None


def infer_print_pages(raw_pages: List[str]) -> Tuple[List[Optional[int]], Optional[int]]:
    """Compute printed page numbers using dominant (pdf_page - print_page) offset."""
    detected: List[Optional[int]] = []
    offsets: List[int] = []
    for pdf_page, text in enumerate(raw_pages, 1):
        lines = [ln for ln in text.splitlines() if ln.strip()]
        pno = detect_printed_page_number(lines)
        detected.append(pno)
        if pno is not None:
            offsets.append(pdf_page - pno)

    dominant_offset: Optional[int] = None
    if offsets:
        # Pick most frequent plausible non-negative offset
        counts = Counter(off for off in offsets if -2 <= off <= 20)
        if counts:
            dominant_offset = counts.most_common(1)[0][0]

    resolved: List[Optional[int]] = []
    for pdf_page, pno in enumerate(detected, 1):
        if pno is not None:
            resolved.append(pno)
        elif dominant_offset is not None:
            est = pdf_page - dominant_offset
            resolved.append(est if est >= 1 else None)
        else:
            resolved.append(None)
    return resolved, dominant_offset


def clean_and_split_paragraphs(page_text: str, current_section: str) -> Tuple[List[Tuple[str, str]], str]:
    """Split page text into clean paragraphs while tracking section headings."""
    lines = page_text.splitlines()
    # Strip trailing/leading lone page-number marker lines
    while lines and (_PRINT_PAGE_FOOTER_RE.match(lines[-1].strip()) or _ROMAN_FOOTER_RE.match(lines[-1].strip())):
        lines.pop()
    while lines and not lines[-1].strip():
        lines.pop()

    blocks: List[Tuple[str, str]] = []
    buf: List[str] = []
    sec = current_section

    def flush() -> None:
        nonlocal buf
        joined = "\n".join(buf).strip()
        buf = []
        if not joined:
            return
        joined = re.sub(r"[ \t]+", " ", joined)
        # Split overly long blocks (> 750 chars) at sentence boundaries
        if len(joined) <= 750:
            blocks.append((sec, joined))
            return
        sentences = re.split(r"(?<=[.다요\?\!])\s+", joined)
        curr = ""
        for sent in sentences:
            if curr and len(curr) + 1 + len(sent) > 700:
                blocks.append((sec, curr.strip()))
                curr = sent
            else:
                curr = (curr + " " + sent).strip() if curr else sent
        if curr.strip():
            blocks.append((sec, curr.strip()))

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if len(stripped) <= 90 and _SECTION_HEADING_RE.match(stripped):
            flush()
            m = re.match(r"^([1-9][0-9]?(?:\.[0-9]+){0,4})\s+", stripped)
            if m:
                sec = m.group(1)
            elif "사건" in stripped and "요약" in stripped:
                sec = "사건요약"
            elif "결론" in stripped or "결 론" in stripped:
                sec = "결론"
            elif "붙임" in stripped or "붙 임" in stripped:
                sec = re.sub(r"\s+", " ", stripped[:24])
            buf.append(stripped)
            continue
        buf.append(stripped)
    flush()

    # Merge tiny isolated blocks (< 25 chars) into adjacent paragraph if same section
    merged: List[Tuple[str, str]] = []
    for b_sec, b_txt in blocks:
        if merged and len(b_txt) < 25 and merged[-1][0] == b_sec and len(merged[-1][1]) < 650:
            merged[-1] = (b_sec, merged[-1][1] + "\n" + b_txt)
        else:
            merged.append((b_sec, b_txt))
    return merged, sec


def format_paragraph_header(para_id: str, pdf_page: int, print_page: Optional[int], section: str) -> str:
    """Format canonical paragraph header string specified in S0."""
    print_str = f"인쇄 {print_page}쪽" if print_page is not None else "인쇄 없음"
    return f"[{para_id}] (PDF {pdf_page}쪽 · {print_str} · §{section})"


def build_chunks(paragraphs: List[Dict[str, Any]], max_tokens: int = 6000, overlap_paras: int = 2) -> List[Dict[str, Any]]:
    """Group paragraphs into ~6,000-token chunks preferring section boundaries with 2-paragraph overlap."""
    if not paragraphs:
        return []
    chunks_raw: List[List[Dict[str, Any]]] = []
    start = 0
    n = len(paragraphs)
    while start < n:
        tok_sum = 0
        end = start
        last_sec_boundary: Optional[int] = None
        while end < n:
            p = paragraphs[end]
            p_tok = estimate_tokens(p["header"] + " " + p["text"])
            if end > start and tok_sum + p_tok > max_tokens:
                break
            if end > start and p["section"] != paragraphs[end - 1]["section"] and tok_sum >= int(max_tokens * 0.65):
                last_sec_boundary = end
            tok_sum += p_tok
            end += 1
        if end < n and last_sec_boundary is not None and last_sec_boundary > start + overlap_paras:
            end = last_sec_boundary
        chunks_raw.append(paragraphs[start:end])
        if end >= n:
            break
        next_start = max(start + 1, end - overlap_paras)
        start = next_start

    total = len(chunks_raw)
    chunks: List[Dict[str, Any]] = []
    for idx, plist in enumerate(chunks_raw, 1):
        rendered_lines = [f"{p['header']} {p['text']}" for p in plist]
        chunk_text = "\n\n".join(rendered_lines)
        chunks.append({
            "chunk_no": idx,
            "chunk_total": total,
            "para_ids": [p["para_id"] for p in plist],
            "token_estimate": estimate_tokens(chunk_text),
            "text": chunk_text,
        })
    return chunks


def ensure_fixed_splits(cases: List[Dict[str, Any]], splits_path: Path) -> Dict[str, Any]:
    """Create deterministic event-level splits once before AI runs; never overwrite if existing."""
    if splits_path.exists():
        return load_json(splits_path)

    # Sort queue IDs deterministically by sha256(queue_id) -> 8 test + 30 cv_pool (4 folds: 8,8,7,7)
    ranked = sorted(
        cases,
        key=lambda c: hashlib.sha256(c["queue_id"].encode("utf-8")).hexdigest(),
    )
    test_ids = sorted(c["queue_id"] for c in ranked[:8])
    cv_ids = sorted(c["queue_id"] for c in ranked[8:])
    # Distribute 30 cv_pool items across 4 folds [8, 8, 7, 7]
    fold_sizes = [8, 8, 7, 7]
    folds: Dict[str, List[str]] = {}
    cursor = 0
    case_to_split: Dict[str, str] = {qid: "test" for qid in test_ids}
    for f_idx, f_size in enumerate(fold_sizes):
        fold_name = f"fold_{f_idx}"
        f_list = cv_ids[cursor : cursor + f_size]
        cursor += f_size
        folds[fold_name] = f_list
        for qid in f_list:
            case_to_split[qid] = fold_name

    splits = {
        "schema_version": "1.0",
        "policy": "Fixed deterministic event-level split prior to any AI invocation (8 test + 4-fold 30 cv_pool).",
        "total_cases": len(cases),
        "test": test_ids,
        "folds": folds,
        "case_to_split": {c["queue_id"]: case_to_split[c["queue_id"]] for c in cases},
    }
    dump_json(splits_path, splits)
    return splits


def preprocess_case(
    case: Dict[str, Any],
    pdf_path: Path,
    out_dir: Path,
    split_name: str,
    use_ocr: bool = True,
) -> Dict[str, Any]:
    """Run S0 preprocessing on one PDF file and write meta.json, paragraphs.jsonl, chunks.jsonl."""
    actual_sha = sha256_file(pdf_path)
    actual_size = pdf_path.stat().st_size
    page_count = get_pdf_page_count(pdf_path)

    page_texts: List[str] = []
    methods: List[str] = []
    ocr_pages: List[int] = []

    force_reason = FORCE_OCR_CASES.get(case["queue_id"]) if use_ocr else None

    for pno in range(1, page_count + 1):
        txt = extract_page_pdftotext(pdf_path, pno)
        method = "pdftotext"
        if force_reason:
            ocr_txt = ocr_page_tesseract(pdf_path, pno)
            if len(re.sub(r"\s+", "", ocr_txt)) >= 20:
                txt = ocr_txt
                method = "tesseract_kor"
                ocr_pages.append(pno)
        elif use_ocr and needs_ocr_fallback(txt):
            ocr_txt = ocr_page_tesseract(pdf_path, pno)
            if len(re.sub(r"\s+", "", ocr_txt)) > len(re.sub(r"\s+", "", txt)) or hangul_ratio(ocr_txt) > hangul_ratio(txt):
                txt = ocr_txt
                method = "tesseract_kor"
                ocr_pages.append(pno)
        page_texts.append(txt)
        methods.append(method)

    print_pages, dominant_offset = infer_print_pages(page_texts)

    paragraphs: List[Dict[str, Any]] = []
    current_section = "표지/개요"
    for pno in range(1, page_count + 1):
        txt = page_texts[pno - 1]
        if pno == 1 and "요약" not in txt[:120]:
            current_section = "표지"
        blocks, current_section = clean_and_split_paragraphs(txt, current_section)
        if not blocks:
            # Keep minimal placeholder only if page has content; skip completely blank pages
            continue
        for seq, (sec, b_txt) in enumerate(blocks, 1):
            para_id = f"{case['queue_id']}-p{pno:03d}-{seq:02d}"
            pr_page = print_pages[pno - 1]
            header = format_paragraph_header(para_id, pno, pr_page, sec)
            paragraphs.append({
                "para_id": para_id,
                "case_id": case["queue_id"],
                "pdf_page": pno,
                "print_page": pr_page,
                "section": sec,
                "header": header,
                "extraction_method": methods[pno - 1],
                "text": b_txt,
            })

    chunks = build_chunks(paragraphs)
    full_text = "\n".join(p["text"] for p in paragraphs)
    overall_hangul = round(hangul_ratio(full_text), 4)
    total_tokens = sum(estimate_tokens(p["text"]) for p in paragraphs)

    meta = {
        "queue_id": case["queue_id"],
        "event_id": case["event_id"],
        "event_year": case["event_year"],
        "event_date": case["event_date"],
        "report_number": case["report_number"],
        "split": split_name,
        "local_pdf": str(pdf_path.name),
        "actual_sha256": actual_sha,
        "expected_sha256": case["expected_sha256"],
        "sha256_match": actual_sha == case["expected_sha256"],
        "actual_size_bytes": actual_size,
        "actual_pdf_pages": page_count,
        "expected_pdf_pages": case["expected_pdf_pages"],
        "pages_match": page_count == case["expected_pdf_pages"],
        "dominant_print_offset": dominant_offset,
        "ocr_pages": ocr_pages,
        "ocr_page_count": len(ocr_pages),
        "hangul_ratio": overall_hangul,
        "paragraph_count": len(paragraphs),
        "chunk_count": len(chunks),
        "total_token_estimate": total_tokens,
        "ocr_quality_ok": overall_hangul >= 0.20 and len(paragraphs) > 0,
    }
    if force_reason:
        meta["forced_ocr_reason"] = force_reason

    case_dir = out_dir / case["queue_id"]
    case_dir.mkdir(parents=True, exist_ok=True)
    dump_json(case_dir / "meta.json", meta)
    dump_jsonl(case_dir / "paragraphs.jsonl", paragraphs)
    dump_jsonl(case_dir / "chunks.jsonl", chunks)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="S0 deterministic PDF preprocessing pipeline.")
    parser.add_argument("--case", help="Process only one queue_id (e.g. ROOT-001)")
    parser.add_argument("--all", action="store_true", help="Process all 38 cases")
    parser.add_argument("--no-ocr", action="store_true", help="Disable OCR fallback")
    args = parser.parse_args()

    registry = load_drive_sources()
    cases = registry["cases"]
    splits = ensure_fixed_splits(cases, SET_INDEX_DIR / "splits.json")

    target_cases = cases
    if args.case and not args.all:
        target_cases = [c for c in cases if c["queue_id"] == args.case]
        if not target_cases:
            print(f"Case not found: {args.case}", file=sys.stderr)
            return 2

    metas: List[Dict[str, Any]] = []
    failures = 0
    for idx, case in enumerate(target_cases, 1):
        pdf_path = SOURCES_DIR / case["local_filename"]
        if not pdf_path.exists():
            print(f"[{idx:02d}/{len(target_cases):02d}] {case['queue_id']} MISSING PDF: {pdf_path}", file=sys.stderr)
            failures += 1
            continue
        split_name = splits["case_to_split"][case["queue_id"]]
        meta = preprocess_case(case, pdf_path, DATA_PREPROCESSED_DIR, split_name, use_ocr=not args.no_ocr)
        metas.append(meta)
        if not (meta["sha256_match"] and meta["pages_match"] and meta["ocr_quality_ok"]):
            failures += 1
        print(
            f"[{idx:02d}/{len(target_cases):02d}] {meta['queue_id']} | split={split_name:6s} | "
            f"sha={'OK' if meta['sha256_match'] else 'ERR'} | pg={meta['actual_pdf_pages']} | "
            f"ocr={meta['ocr_page_count']} | hangul={meta['hangul_ratio']:.2f} | "
            f"paras={meta['paragraph_count']} | chunks={meta['chunk_count']} | tok~{meta['total_token_estimate']}"
        )

    if args.all or len(target_cases) == len(cases):
        manifest = {
            "schema_version": "1.0",
            "total_cases": len(metas),
            "sha256_mismatch": sum(1 for m in metas if not m["sha256_match"]),
            "page_count_mismatch": sum(1 for m in metas if not m["pages_match"]),
            "low_hangul_cases": [m["queue_id"] for m in metas if not m["ocr_quality_ok"]],
            "total_paragraphs": sum(m["paragraph_count"] for m in metas),
            "total_chunks": sum(m["chunk_count"] for m in metas),
            "excluded_duplicates": registry.get("excluded_duplicates", []),
            "cases": metas,
        }
        dump_json(SET_INDEX_DIR / "manifest.json", manifest)

        lines = [
            f"# S0 전처리 결과 요약 ({len(metas)}건)",
            "",
            f"- 전체 처리 사건: **{manifest['total_cases']}건** (중복 제외 Drive 파일: `19dpYCGMAgVJ4fblVnIHewHCF9FSdHDTj`)",
            f"- SHA-256 불일치: **{manifest['sha256_mismatch']}건**",
            f"- 물리 쪽수 불일치: **{manifest['page_count_mismatch']}건**",
            f"- 한글 인식 품질 미달: **{len(manifest['low_hangul_cases'])}건** {manifest['low_hangul_cases']}",
            f"- 총 추출 문단: **{manifest['total_paragraphs']}개** / 총 청크: **{manifest['total_chunks']}개**",
            "",
            "| 사건 | 사건ID | Split | 쪽수 | OCR 쪽 | 한글비율 | 문단 | 청크 | 추정토큰 | SHA/쪽 |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for m in metas:
            ok_str = "OK" if (m["sha256_match"] and m["pages_match"] and m["ocr_quality_ok"]) else "CHECK"
            lines.append(
                f"| {m['queue_id']} | {m['event_id']} | {m['split']} | {m['actual_pdf_pages']} | "
                f"{m['ocr_page_count']} | {m['hangul_ratio']:.2f} | {m['paragraph_count']} | "
                f"{m['chunk_count']} | {m['total_token_estimate']} | {ok_str} |"
            )
        (SET_INDEX_DIR / "s0_preprocess_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
