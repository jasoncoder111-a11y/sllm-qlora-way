"""Download the 38 canonical OPIS PDFs from Google Drive (excluding duplicates)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from common import INDEX_DIR, SOURCES_DIR, load_drive_sources, sha256_file


def get_pdf_page_count(pdf_path: Path) -> int:
    """Return physical PDF page count using pdfinfo (fallback pypdf)."""
    res = subprocess.run(
        ["pdfinfo", str(pdf_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            if line.startswith("Pages:"):
                return int(line.split(":", 1)[1].strip())
    from pypdf import PdfReader  # type: ignore

    return len(PdfReader(str(pdf_path)).pages)


def download_case_pdf(case: Dict[str, Any], sources_dir: Path, force: bool = False) -> Dict[str, Any]:
    """Download one case PDF if needed and verify SHA-256, size, and page count."""
    sources_dir.mkdir(parents=True, exist_ok=True)
    dest = sources_dir / case["local_filename"]
    expected_sha = case["expected_sha256"]
    expected_pages = case["expected_pdf_pages"]
    expected_size = case["expected_size_bytes"]

    needs_download = force or not dest.exists()
    if dest.exists() and not force:
        if dest.stat().st_size != expected_size or sha256_file(dest) != expected_sha:
            needs_download = True

    if needs_download:
        cmd = ["gdrive", "readonly", "download", case["drive_id"], "--out", str(dest)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"gdrive download failed for {case['queue_id']}: {proc.stderr or proc.stdout}")

    actual_size = dest.stat().st_size
    actual_sha = sha256_file(dest)
    actual_pages = get_pdf_page_count(dest)
    sha_ok = actual_sha == expected_sha
    pages_ok = actual_pages == expected_pages
    size_ok = actual_size == expected_size

    return {
        "queue_id": case["queue_id"],
        "event_id": case["event_id"],
        "drive_id": case["drive_id"],
        "local_path": str(dest),
        "actual_size_bytes": actual_size,
        "expected_size_bytes": expected_size,
        "size_match": size_ok,
        "actual_sha256": actual_sha,
        "expected_sha256": expected_sha,
        "sha256_match": sha_ok,
        "actual_pdf_pages": actual_pages,
        "expected_pdf_pages": expected_pages,
        "pages_match": pages_ok,
        "ok": sha_ok and pages_ok and size_ok,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Download 38 unique OPIS PDFs from Google Drive.")
    parser.add_argument("--case", help="Optional single queue_id (e.g. ROOT-001)")
    parser.add_argument("--force", action="store_true", help="Re-download even if local file matches")
    args = parser.parse_args()

    registry = load_drive_sources()
    cases = registry["cases"]
    if args.case:
        cases = [c for c in cases if c["queue_id"] == args.case]
        if not cases:
            print(f"Case not found: {args.case}", file=sys.stderr)
            return 2

    results: List[Dict[str, Any]] = []
    failures = 0
    for idx, case in enumerate(cases, 1):
        try:
            rec = download_case_pdf(case, SOURCES_DIR, force=args.force)
            results.append(rec)
            status = "PASS" if rec["ok"] else "MISMATCH"
            if not rec["ok"]:
                failures += 1
            print(
                f"[{idx:02d}/{len(cases):02d}] {case['queue_id']} {case['event_id']} | "
                f"{status} | pages={rec['actual_pdf_pages']}/{rec['expected_pdf_pages']} | "
                f"bytes={rec['actual_size_bytes']}"
            )
        except Exception as exc:
            failures += 1
            results.append({"queue_id": case["queue_id"], "ok": False, "error": str(exc)})
            print(f"[{idx:02d}/{len(cases):02d}] {case['queue_id']} ERROR: {exc}", file=sys.stderr)

    summary = {
        "total_attempted": len(cases),
        "passed": sum(1 for r in results if r.get("ok")),
        "failed": failures,
        "excluded_duplicates": registry.get("excluded_duplicates", []),
        "results": results,
    }
    report_path = INDEX_DIR / "download_verification.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
