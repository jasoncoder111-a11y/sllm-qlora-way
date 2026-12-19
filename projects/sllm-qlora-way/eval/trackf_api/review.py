"""트랙 F: Claude Fable 검수자 3명(A·B·C)과 조정자(D)로 OPIS 검토큐를 검수한다.

  python review.py check                    자료 점검(무료, API 호출 없음)
  python review.py run --set test --limit 1 사건 1건만 시험
  python review.py run --set test           신규 15건의 필수 90행
  python review.py run --set extra          미표본 158행(표본에서 weak가 나왔을 때)
  python review.py run --set train          기존 38건의 필수 124행
  python review.py export                   지금까지의 결과로 엑셀·라벨·요약 다시 만들기

끝난 요청은 out/raw/에 저장되므로, 멈췄다면 같은 명령을 다시 실행해 이어서 한다.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font

ROOT = Path(__file__).resolve().parent
DATA, OUT = ROOT / "data", ROOT / "out"
RAW = OUT / "raw"
MODEL, EFFORT = "claude-fable-5-2", "high"
# $/100만 토큰 (2026-11 기준): 입력, 캐시 쓰기(5분), 캐시 읽기, 출력
PRICE = (8.00, 10.00, 0.20, 40.00)
REVIEWERS = {
    "A": "운전·절차 관점: 절차서 사용, 작업 관리, 운전 판단, 설비 여유도를 먼저 살핍니다.",
    "B": "인적·조직 관점: 의사소통, 교육, 리더십, 책임, 업무환경을 먼저 살핍니다.",
    "C": "증거 점검 관점: 인용이 속성 정의를 정말 뒷받침하는지, 결과론이나 과잉 해석은 아닌지, 반대 근거는 없는지를 먼저 살핍니다.",
}
QUOTE = {"type": "object", "additionalProperties": False, "required": ["para_id", "quote"],
         "properties": {"para_id": {"type": "string"}, "quote": {"type": "string"}}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {"items": {
    "type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["attribute", "evidence_level", "evidence", "counter_evidence", "reason", "decision", "confidence"],
        "properties": {
            "attribute": {"type": "string"},
            "evidence_level": {"type": "string", "enum": ["stated", "inferred", "none"]},
            "evidence": {"type": "array", "items": QUOTE},
            "counter_evidence": {"type": "array", "items": QUOTE},
            "reason": {"type": "string"},
            "decision": {"type": "string", "enum": ["weak", "not_weak", "보류"]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        }}}}}


class BudgetStop(Exception):
    pass


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def jsave(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------- 자료
def load_rows() -> list[dict]:
    """검토큐에서 검수에 필요한 열만 읽는다. 기존 세 AI의 판정은 읽지 않는다."""
    wb = openpyxl.load_workbook(DATA / "review.xlsx", read_only=True)
    it = wb["전문가_검토큐"].iter_rows(values_only=True)
    head = list(next(it))
    cols = [head.index(c) for c in ("검수대상", "용도", "검토키", "관리번호", "속성코드", "속성명", "속성_정의")]
    rows = []
    for r in it:
        must, use, key, case, code, name, definition = (r[i] for i in cols)
        group = ("test" if must == "필수" else "extra") if use == "test" else ("train" if must == "필수" else None)
        rows.append({"key": key, "case": case, "attribute": code, "name": name, "definition": definition, "set": group})
    wb.close()
    return rows


def load_paras(case: str) -> dict[str, dict]:
    with open(DATA / "preprocessed" / case / "paragraphs.jsonl", encoding="utf-8") as f:
        return {p["para_id"]: p for p in map(json.loads, filter(str.strip, f))}


def locate(quote: str, text: str) -> str | None:
    """공백 차이를 무시하고 quote를 찾아, 원문에 있는 그대로의 문자열을 돌려준다."""
    text = unicodedata.normalize("NFC", text)
    idx = [i for i, ch in enumerate(text) if not ch.isspace()]
    q = "".join(unicodedata.normalize("NFC", quote).split())
    pos = "".join(text[i] for i in idx).find(q) if q else -1
    return None if pos < 0 else text[idx[pos]:idx[pos + len(q) - 1] + 1]


BULLET = r"(?:[-•·∙⇒→○●□■◦▪※☞☜*<\[(]|\d{1,2}[.)]|[가-하][.)]|[①-⑳])"
# 문장이 끝나는 자리: 글자 뒤 마침표, 빈 줄, 글머리표로 시작하는 새 줄 앞
BOUNDARY = re.compile(rf"(?<=[가-힣A-Za-z)\]])[.?!](?=\s)|\n(?=\s*\n)|\n(?=\s*{BULLET})")


def flow(text: str) -> str:
    """PDF 줄바꿈으로 끊긴 문장을 이어서 보여 준다. 짧은 줄(표·제목)과 글머리표 앞은 그대로 둔다.
    줄바꿈만 빈칸으로 바꾸므로 공백을 무시하는 locate()로 원문을 그대로 찾을 수 있다."""
    lines = text.split("\n")
    out = lines[0]
    for prev, cur in zip(lines, lines[1:]):
        joined = len(prev.strip()) >= 25 and cur.strip() and not re.match(rf"\s*{BULLET}", cur)
        out += (" " if joined else "\n") + cur
    return out


def widen(quote: str, text: str) -> str:
    """원문에 있는 인용이 문장 중간에서 끊겼으면 같은 문단 안에서 문장 경계까지 넓힌다(200자 이내).
    문장 전체가 200자를 넘으면 끊긴 낱말만 채운다. 결과도 항상 원문 그대로의 연속된 문자열이다."""
    text = unicodedata.normalize("NFC", text)
    i = text.find(quote)
    if i < 0:
        return quote
    j = i + len(quote)
    cuts = [0, *(m.end() for m in BOUNDARY.finditer(text)), len(text)]
    start, end = max(c for c in cuts if c <= i), min(c for c in cuts if c >= j)
    w_start, w_end = i, j
    if not re.search(r"[ \t]$|^$", text[:i]):
        w_start = re.search(r"\S*\s?\S*$" if text[i - 1] == "\n" else r"\S*$", text[:i]).start()
    if not re.match(r"[ \t]|$", text[j:]):
        w_end = j + re.match(r"\n?\S*", text[j:]).end()
    for s, e in ((start, end), (w_start, end), (start, w_end), (w_start, w_end), (i, w_end), (w_start, j)):
        found = text[s:e].strip()
        if len(found) <= 200:
            return found
    return quote


def problems(item: dict, paras: dict, final: bool) -> list[str]:
    """형식과 인용을 검사하고, 맞는 인용은 원문 표기로 바꿔 둔다."""
    errs = []
    for field in ("evidence", "counter_evidence"):
        for e in item[field]:
            p = paras.get(e["para_id"])
            found = locate(e["quote"], p["text"]) if p else None
            if p is None:
                errs.append(f"{field}: 문단 {e['para_id']}이 없음")
            elif found is None:
                errs.append(f"{field}: {e['para_id']}에 그대로 없는 인용: {e['quote'][:60]}")
            elif len(found) > 200:
                errs.append(f"{field}: {e['para_id']} 인용이 200자를 넘음({len(found)}자)")
            else:
                e["quote"] = found
    if item["decision"] == "weak":
        if not 1 <= len(item["evidence"]) <= 3:
            errs.append("weak에는 evidence가 1~3개 있어야 함")
        if item["evidence_level"] == "none":
            errs.append("weak의 evidence_level은 stated 또는 inferred여야 함")
        if item["evidence_level"] == "inferred" and len({e["para_id"] for e in item["evidence"]}) < 2:
            errs.append("inferred weak에는 서로 다른 문단의 인용이 2개 이상 필요함")
    if final and item["decision"] == "보류":
        errs.append("조정자는 weak 또는 not_weak로 정해야 함")
    if not item["reason"].strip():
        errs.append("reason이 비어 있음")
    return errs


# ---------------------------------------------------------------- API
class Panel:
    def __init__(self, max_usd: float):
        import anthropic
        self.client = anthropic.Anthropic(max_retries=5, timeout=1800.0)
        self.max_usd, self.usd, self.lock = max_usd, 0.0, threading.Lock()
        rules = (DATA / "decision_rules.md").read_text(encoding="utf-8")
        self.system = (ROOT / "criteria.md").read_text(encoding="utf-8") + "\n\n" + rules

    def ask(self, report: str, task: str) -> dict:
        with self.client.beta.messages.stream(
            model=MODEL, max_tokens=64000, system=self.system,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": [
                {"type": "text", "text": report, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": task}]}],
        ) as stream:
            msg = stream.get_final_message()
        u = msg.usage
        n = (u.input_tokens, u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0, u.output_tokens)
        usd = sum(a * b for a, b in zip(n, PRICE)) / 1e6
        with self.lock:
            self.usd += usd
        if msg.stop_reason != "end_turn":
            raise RuntimeError(f"응답이 완성되지 않음: stop_reason={msg.stop_reason}")
        text = "".join(b.text for b in msg.content if b.type == "text")
        return {"items": json.loads(text)["items"], "model": msg.model, "usd": usd, "tokens": n}

    def judge(self, report: str, paras: dict, rows: list[dict], task: str, final: bool) -> dict:
        """판정을 받고 검증한다. 틀린 행은 오류를 알려 한 번만 고치게 한다."""
        with self.lock:
            if self.usd >= self.max_usd:
                raise BudgetStop()
        want = {r["attribute"] for r in rows}
        good, bad, usd, models = {}, {}, 0.0, set()

        def take(ans: dict, allowed: set[str]) -> None:
            nonlocal usd
            usd += ans["usd"]
            models.add(ans["model"])
            seen = set()
            for it in ans["items"]:
                code = it["attribute"]
                if code not in allowed or code in seen:
                    continue
                seen.add(code)
                errs = problems(it, paras, final)
                it["model"] = ans["model"]
                if errs:
                    bad[code] = {**it, "errors": errs}
                else:
                    good[code] = it
                    bad.pop(code, None)
            for code in allowed - seen - set(bad):
                bad[code] = {"attribute": code, "errors": ["결과가 빠짐"]}

        take(self.ask(report, task), want)
        if bad:
            retry = [r for r in rows if r["attribute"] in bad]
            note = json.dumps([{k: v for k, v in bad[r["attribute"]].items() if k != "model"} for r in retry], ensure_ascii=False, indent=1)
            take(self.ask(report, task + "\n\n[다시 낼 속성]\n이전 답에서 아래 속성만 검증을 통과하지 못했습니다. errors를 확인하고 원문을 다시 본 뒤, "
                 "이 속성들만 결과를 내세요. 근거가 원문에 없다면 판정도 다시 생각하세요.\n" + note), set(bad))
        return {"items": good, "invalid": bad, "usd": usd, "models": sorted(models), "effort": EFFORT,
                "finished": dt.datetime.now().isoformat(timespec="seconds")}


def attr_list(rows: list[dict]) -> str:
    return "\n".join(f"- {r['attribute']} ({r['name']}): {r['definition']}" for r in rows)


def raw_path(who: str, group: str, case: str) -> Path:
    return RAW / who / f"{group}_{case}.json"


def settle(group: str, case: str, rows: list[dict]) -> dict[str, dict]:
    """A·B·C 결과로 행마다 일치/이견을 정한다."""
    res = {w: jload(raw_path(w, group, case)) for w in REVIEWERS}
    out = {}
    for r in rows:
        code = r["attribute"]
        items = {w: res[w]["items"].get(code) for w in REVIEWERS}
        votes = {w: (i["decision"] if i else "검증실패") for w, i in items.items()}
        agreed = len(set(votes.values())) == 1 and votes["A"] in ("weak", "not_weak")
        out[code] = {"votes": votes, "items": items, "agreed": agreed}
    return out


def run_case(panel: Panel, group: str, case: str, rows: list[dict]) -> None:
    paras = load_paras(case)
    report = f"[사건보고서 {case}]\n\n" + "\n\n".join(
        f"[{p['para_id']}] (PDF {p['pdf_page']}쪽 · {p['section']})\n{flow(p['text'])}" for p in paras.values())
    for who, view in REVIEWERS.items():  # 차례로 보내 두 번째부터 보고서 본문을 캐시에서 읽는다
        path = raw_path(who, group, case)
        if not path.exists():
            jsave(path, panel.judge(report, paras, rows, f"[검수자 {who}]\n{view} 관점은 먼저 살필 곳일 뿐, 판정 기준은 같습니다.\n\n"
                                    f"[판정할 속성]\n{attr_list(rows)}", final=False))
    split = [r for r in rows if not settle(group, case, rows)[r["attribute"]]["agreed"]]
    path = raw_path("D", group, case)
    if split and not path.exists():
        state, blocks = settle(group, case, rows), []
        for r in split:
            ops = [i for i in state[r["attribute"]]["items"].values() if i]
            random.Random(r["key"]).shuffle(ops)  # 누구 의견인지 가린다
            view = [{k: o[k] for k in ("decision", "evidence_level", "evidence", "counter_evidence", "reason")} for o in ops]
            blocks.append(f"## {r['attribute']}\n" + json.dumps(view, ensure_ascii=False, indent=1))
        task = ("[조정자]\n독립 검수자들의 의견이 갈린 속성입니다. 원문을 직접 다시 보고 최종 판정을 정하세요. 다수결로 정하지 않습니다. "
                "보류는 쓸 수 없고 weak 또는 not_weak로 정합니다. reason에는 의견이 어디서 갈렸고 왜 이렇게 정했는지 적습니다.\n\n"
                f"[판정할 속성]\n{attr_list(split)}\n\n[검수자 의견]\n" + "\n\n".join(blocks))
        jsave(path, panel.judge(report, paras, split, task, final=True))


# ---------------------------------------------------------------- 결과
def collect(rows: list[dict]) -> list[dict]:
    done, by = [], {}
    for r in rows:
        if r["set"]:
            by.setdefault((r["set"], r["case"]), []).append(r)
    for (group, case), rs in sorted(by.items()):
        if not all(raw_path(w, group, case).exists() for w in REVIEWERS):
            continue
        state = settle(group, case, rs)
        dp = raw_path("D", group, case)
        if any(not s["agreed"] for s in state.values()) and not dp.exists():
            continue
        d_items = jload(dp)["items"] if dp.exists() else {}
        # train만 넓힌다: test·extra는 2026-12-19에 고정한 정답과 같아야 한다. raw에는 검수자가 고른 인용이 그대로 남는다.
        paras = load_paras(case) if group == "train" else {}
        for r in rs:
            s = state[r["attribute"]]
            final = s["items"]["C"] if s["agreed"] else d_items.get(r["attribute"])
            if final and paras:
                final = {**final, "evidence": [{**e, "quote": widen(e["quote"], paras[e["para_id"]]["text"])} for e in final["evidence"]]}
            models = {i["model"] for i in [*s["items"].values(), final] if i}
            done.append({**r, "votes": s["votes"], "agreed": s["agreed"], "final": final, "model": " + ".join(sorted(models))})
    return done


def kappa(votes: list[list[str]]) -> float | None:
    cats = {v for row in votes for v in row}
    n = len(votes)
    if not n:
        return None
    pi = sum(sum(row.count(c) * (row.count(c) - 1) for c in cats) / 6 for row in votes) / n
    pe = sum((sum(row.count(c) for row in votes) / (3 * n)) ** 2 for c in cats)
    return None if pe == 1 else round((pi - pe) / (1 - pe), 3)


def export(rows: list[dict]) -> None:
    done = collect(rows)
    if not done:
        print("아직 끝난 사건이 없습니다.")
        return
    man = jload(DATA / "manifest.json")
    res = {d["key"]: d for d in done}
    test_keys = {r["key"] for r in rows if r["set"] == "test"}
    sample_weak = sorted(k for k in man["sample"] if k in res and res[k]["final"] and res[k]["final"]["decision"] == "weak")
    sample_open = [k for k in man["sample"] if k in res and not res[k]["final"]]
    extra_done = {r["key"] for r in rows if r["set"] == "extra"} & set(res)
    rule_ok = test_keys <= set(res) and not sample_weak and not sample_open and not extra_done

    labels = []
    for d in done:
        if d["final"]:
            weak = d["final"]["decision"] == "weak"
            labels.append({"case_id": d["case"], "attribute": d["attribute"], "vulnerable": weak, "rationale": d["final"]["reason"],
                           "evidence": [{"span_id": e["para_id"], "quote": e["quote"]} for e in d["final"]["evidence"]] if weak else [],
                           "source": "ai_panel", "generator": d["model"], "panel_agreement": "일치" if d["agreed"] else "이견"})
    if rule_ok:
        labels += [{"case_id": r["case"], "attribute": r["attribute"], "vulnerable": False,
                    "rationale": "표본 40건에서 취약이 나오지 않아 비취약으로 둠(개별 검수 안 함)", "evidence": [],
                    "source": "sample_rule", "generator": MODEL, "panel_agreement": None} for r in rows if r["set"] == "extra"]
    OUT.mkdir(exist_ok=True)
    with open(OUT / "trackF_labels.jsonl", "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in labels)

    wb = openpyxl.load_workbook(DATA / "review.xlsx")
    ws = wb["전문가_검토큐"]
    head = {c.value: c.column for c in ws[1]}
    for name in ("AI검수_A", "AI검수_B", "AI검수_C", "AI검수_일치"):
        head[name] = ws.max_column + 1
        ws.cell(1, head[name], name).font = Font(bold=True)
    for i in range(2, ws.max_row + 1):
        d = res.get(ws.cell(i, head["검토키"]).value)
        if not d:
            continue
        f, ev = d["final"], d["final"]["evidence"] if d["final"] and d["final"]["decision"] == "weak" else []
        vals = {"전문가_판정": f["decision"] if f else None, "전문가_사유": f["reason"] if f else "미확정: 인용 검증을 통과하지 못함",
                "근거_문단ID": "\n".join(e["para_id"] for e in ev), "근거_인용": "\n---\n".join(e["quote"] for e in ev),
                "검토자": f"AI-검수단({d['model']})", "검토일": dt.date.today().isoformat(),
                **{f"AI검수_{w}": v for w, v in d["votes"].items()}, "AI검수_일치": "일치" if d["agreed"] else "이견"}
        for name, v in vals.items():
            c = ws.cell(i, head[name], v or None)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if c.data_type == "f":
                c.data_type = "s"
    xlsx = OUT / "OPIS_trackF_review.xlsx"
    try:
        wb.save(xlsx)
    except PermissionError:
        print(f"[알림] {xlsx.name}이 엑셀에서 열려 있어 저장하지 못했습니다. 닫고 python review.py export를 실행하세요.")

    raws = [jload(p) for p in RAW.glob("*/*.json")]
    summ = {"model_requested": MODEL, "models_served": sorted({m for r in raws for m in r["models"]}), "effort": EFFORT,
            "usd_estimate": round(sum(r["usd"] for r in raws), 2), "sets": {}}
    for g in ("test", "extra", "train"):
        ds = [d for d in done if d["set"] == g]
        if ds:
            v = [list(d["votes"].values()) for d in ds]
            summ["sets"][g] = {"done": len(ds), "total": sum(r["set"] == g for r in rows),
                               "weak": sum(bool(d["final"]) and d["final"]["decision"] == "weak" for d in ds),
                               "not_weak": sum(bool(d["final"]) and d["final"]["decision"] == "not_weak" for d in ds),
                               "undecided": [d["key"] for d in ds if not d["final"]],
                               "all_three_agree": round(sum(d["agreed"] for d in ds) / len(ds), 3),
                               "pair_agree": {a + b: round(sum(d["votes"][a] == d["votes"][b] for d in ds) / len(ds), 3) for a, b in ("AB", "AC", "BC")},
                               "fleiss_kappa": kappa(v)}
    summ["sample_weak"], summ["sample_undecided"] = sample_weak, sample_open
    if "test" in summ["sets"]:
        summ["extra_158"] = ("표본에 weak가 있어 추가 검수 필요: python review.py run --set extra" if sample_weak and len(extra_done) < 158 else
                             "추가 검수 완료" if len(extra_done) == 158 else
                             "표본 규칙으로 비취약 처리" if rule_ok else "test 필수 90행이 끝나고 표본이 모두 확정되면 결정")
    summ["sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (OUT / "trackF_labels.jsonl", xlsx) if p.exists()}
    jsave(OUT / "summary.json", summ)
    print(json.dumps({k: v for k, v in summ.items() if k != "sha256"}, ensure_ascii=False, indent=1))
    print(f"결과 폴더: {OUT}")


# ---------------------------------------------------------------- 명령
def check(rows: list[dict]) -> None:
    man = jload(DATA / "manifest.json")
    count = {g: sum(r["set"] == g for r in rows) for g in ("test", "extra", "train")}
    assert len(rows) == 807 and count == {"test": 90, "extra": 158, "train": 124}, f"행 수가 다름: {len(rows)} {count}"
    assert {r["key"] for r in rows if r["set"] == "test"} == set(man["full"]) | set(man["sample"]), "표본 목록이 엑셀과 다름"
    assert {r["key"] for r in rows if r["set"] == "extra"} == set(man["unsampled"]), "미표본 목록이 엑셀과 다름"
    chars = {}
    for r in rows:
        if r["case"] not in chars:
            chars[r["case"]] = sum(len(p["text"]) for p in load_paras(r["case"]).values())
    with open(DATA / "pdf_links_38.csv", encoding="utf-8-sig", newline="") as f:
        links = len(list(csv.DictReader(f)))
    print(f"정상: 검토큐 807행 {count}, 보고서 {len(chars)}건 {sum(chars.values()):,}자, PDF {len(list((DATA / 'pdf').glob('*.pdf')))}개, PDF 링크 {links}개")


def run(rows: list[dict], group: str, limit: int | None, workers: int, max_usd: float) -> int:
    import anthropic
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["set"] == group:
            by.setdefault(r["case"], []).append(r)
    cases = sorted(by)[:limit]
    panel, failed, stop = Panel(max_usd), [], threading.Event()

    def work(case: str) -> None:
        if stop.is_set():
            return
        try:
            run_case(panel, group, case, by[case])
            print(f"  {case} 완료 ({len(by[case])}행), 누적 약 ${panel.usd:.2f}", flush=True)
        except BudgetStop:
            stop.set()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.BadRequestError, anthropic.NotFoundError) as e:
            stop.set()
            failed.append((case, f"{type(e).__name__}: {e.message}"))
        except (anthropic.APIError, RuntimeError, ValueError) as e:
            failed.append((case, f"{type(e).__name__}: {e}"))

    print(f"{group}: 사건 {len(cases)}건, 모델 {MODEL}, 이번 실행 한도 ${max_usd:g}")
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, cases))
    if panel.usd >= max_usd:
        print(f"[중단] 비용 한도에 닿았습니다(약 ${panel.usd:.2f}). 같은 명령을 다시 실행하면 이어서 합니다.")
    for case, why in failed:
        print(f"[실패] {case}: {why}")
    export(rows)
    return 1 if failed else 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("export")
    p = sub.add_parser("run")
    p.add_argument("--set", choices=["test", "extra", "train"], required=True)
    p.add_argument("--limit", type=int, help="앞에서부터 사건 몇 건만")
    p.add_argument("--workers", type=int, default=3, help="동시에 처리할 사건 수")
    p.add_argument("--max-usd", type=float, default=30.0, help="이번 실행의 비용 한도(추정)")
    a = ap.parse_args()
    rows = load_rows()
    if a.cmd == "check":
        check(rows)
    elif a.cmd == "export":
        export(rows)
    else:
        return run(rows, a.set, a.limit, a.workers, a.max_usd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
