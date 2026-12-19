"""다른 컴퓨터로 보낼 트랙 F 패키지(zip)를 만든다.

  python build_package.py --repo ~/Documents/opis-test15 --out <opis-trackF.zip>
"""
import argparse
import csv
import io
import json
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()
repo = Path(a.repo).expanduser()
review = repo / "exports/test15/review"
files = {n: HERE / n for n in ("README.md", "review.py", "criteria.md", "requirements.txt")}
files["data/review.xlsx"] = review / "OPIS_53건_3AI_검수통합.xlsx"
files["data/manifest.json"] = review / "review90_manifest.json"
files["data/decision_rules.md"] = repo / "prompts/decision_rules.md"
for p in sorted((repo / "data/preprocessed").glob("ROOT-*/paragraphs.jsonl")):
    files[f"data/preprocessed/{p.parent.name}/paragraphs.jsonl"] = p
for p in sorted((repo / "sources_local").glob("ROOT-1*.pdf")):
    files[f"data/pdf/{p.name}"] = p
top = Path(a.out).stem  # 압축을 풀면 zip과 같은 이름의 폴더가 생긴다
buf = io.StringIO(newline="")
w = csv.writer(buf)
w.writerow(["관리번호", "사건ID", "발생일", "파일명", "링크"])
for c in json.loads((repo / "index/drive_sources_38.json").read_text(encoding="utf-8"))["cases"]:
    w.writerow([c["queue_id"], c["event_id"], c["event_date"], c["drive_name"], f"https://drive.google.com/file/d/{c['drive_id']}/view"])
with zipfile.ZipFile(a.out, "x", zipfile.ZIP_DEFLATED) as z:
    for name, p in files.items():
        z.write(p, f"{top}/{name}")
    z.writestr(f"{top}/data/pdf_links_38.csv", "\ufeff" + buf.getvalue())
print(f"{len(files) + 1}개 파일, {Path(a.out).stat().st_size / 1e6:.1f}MB → {a.out}")
