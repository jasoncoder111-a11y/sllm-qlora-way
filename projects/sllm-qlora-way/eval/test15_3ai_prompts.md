# 신규 15건(test15) 3-AI 분석 지시 프롬프트

작성 2026-12-18. 기준: `worldinyj/opis-gold-benchmarks` main `3929427`의 AGENTS.md, `.claude/commands/opis-batch.md`, `prompts/`, `scripts/`.

## 먼저 알아둘 것

- 파일럿 저장소는 **공개(PUBLIC)** 저장소예요. 15건은 test용이라 판정 결과가 공개되면 안 되므로, 작업은 **원격이 없는 로컬 복제본 `~/Documents/opis-test15`(브랜치 `test15`)에서만** 해요. Claude Code, Antigravity(Gemini), Codex 모두 이 Mac의 같은 폴더에서 작업해요.
- 파일럿 스크립트는 사건 목록이 `index/drive_sources_38.json`으로 고정돼 있어요. 그대로 15건을 넣으면 `build_qlora_dataset.py`가 이 15건을 **학습 데이터에 섞어요(누수).** 그래서 0단계에서 별도 목록으로 분리하고, 학습셋 생성이 holdout에서는 거부되도록 막아요.
- 사건 ID는 `ROOT-101`~`ROOT-115`(발생일 순)로 해요. 기존 38건(ROOT-001~038)과 한눈에 구분되고 스크립트의 ID 형식(`ROOT-숫자3자리`)도 그대로 맞아요.
- 엑셀은 파일럿 `scripts/build_excel.py`가 만드는 `OPIS_Gold_Benchmarks_3AI_Master.xlsx`와 같은 5시트 양식(사건 15 × 속성 40 = 600행)으로 만들어요.
- S4(교육용 보고서, `report.md`)는 정답 라벨에 필요 없으므로 이번에는 하지 않아요(사용량 절약).
- S5b 블라인드 감사는 `prompts/S5b_audit.md` 규칙("작성 트랙과 다른 모델의 새 대화")대로 **서로 다른 모델이 돌려 가며** 해요: Claude 결과 → Gemini가 감사, Gemini 결과 → Codex가 감사, Codex 결과 → Claude가 감사. (파일럿은 트랙마다 방식이 섞여 있었어요.)

## 실행 순서

| 단계 | 누가 | 프롬프트 |
|---|---|---|
| 0. 준비: 작업본, 목록 분리, S0 전처리, 프로토콜 고정 | Claude | **완료** |
| 1. 독립 분석 S1→S5a (3개 동시 진행 가능) | Claude Code / Antigravity / Codex | 프롬프트 A / B / C |
| 2. 교차 블라인드 감사 S5b | 다른 모델의 **새** 대화 | 프롬프트 D |
| 3. 감사 반영(retry_s3b 1회) | 1단계와 같은 트랙 | 프롬프트 A/B/C의 "3단계" 부분 |
| 4. 통합·엑셀 | Claude Code | 프롬프트 E |
| 5. 사람 검수(1표 등 검토큐) | 검수자 3~4명 | 엑셀 `전문가_검토큐` 시트 |
| 6. 평가 고정 | Claude Code(Opus) | `/freeze-eval sllm-qlora-way` |

---

## 0단계 — 준비 (완료, 2026-12-18)

Claude가 이 Mac에서 끝냈어요.
- 작업 폴더: `~/Documents/opis-test15` (파일럿 main `3929427`을 로컬 복제, 브랜치 `test15`, **원격 저장소를 제거해서 push 자체가 안 됨**)
- 사건 목록: `index/drive_sources_test15.json` (ROOT-101~ROOT-115), splits는 `index/test15/splits.json` (15건 모두 holdout)
- 환경변수: **`OPIS_REGISTRY=drive_sources_test15.json`** 을 붙이면 사건 목록·통합 결과·엑셀이 `index/test15/`, `gold/test15/`, `exports/test15/`로 분리돼요. 붙이지 않으면 파일럿 38건 동작 그대로예요.
- `build_qlora_dataset.py`는 holdout 목록이거나 ROOT-101 이상 사건이 있으면 실행을 거부해요(학습 누수 차단).
- S0 전처리 15건: `data/preprocessed/ROOT-101`~`ROOT-115`. 해시·쪽수 일치 15/15, 품질 미달 0건.
- 프로토콜 고정: `index/test15/protocol_lock.json` (prompts·schemas·taxonomy 해시). 분석용 프롬프트와 taxonomy는 파일럿 분석 때와 같아요.

---

## 프롬프트 A — Claude 트랙 (Claude Code, Opus)

```text
OPIS holdout 15건(ROOT-101 ~ ROOT-115)을 Claude 트랙으로 독립 분석해 주세요.

## 작업 위치와 공통 규칙
- 작업 폴더: ~/Documents/opis-test15 (브랜치 test15). 모든 명령은 `OPIS_REGISTRY=drive_sources_test15.json` 을 붙여 실행합니다(예: `OPIS_REGISTRY=drive_sources_test15.json python3 scripts/verify_quotes.py all --case ROOT-101 --model claude`).
- 먼저 AGENTS.md, .claude/commands/opis-batch.md, prompts/decision_rules.md, prompts/S1_facts.md, S2_causes.md, S3a_principles.md, S3b_attributes.md, schemas/*.schema.json, standards/taxonomy.json 을 읽습니다. 산출물 형식은 파일럿 models/claude/cases/ROOT-001/ 을 그대로 따릅니다.
- 입력은 data/preprocessed/ROOT-1NN/ 만 씁니다. 파일명은 메타데이터 근거로 쓰지 않습니다.
- 독립성: models/gemini/, models/chatgpt/, gold/, exports/, ~/Documents/opis-chatgpt 는 열지 않습니다.
- 수정 범위: models/claude/cases/ROOT-1NN/ 만. prompts/, schemas/, standards/, scripts/, index/ 는 수정 금지.
- 실명 금지, 마스킹 구간 복원 금지, 모든 산출물 approved=false, can_ship=false.

## 1단계 — 분석 (S1 → S2 → S3a/S3b → S5a)
- opis-batch.md 방식대로 분석 워커 2명(A, B)에 사건을 나눠 배정합니다(장문·OCR 사건 분산). 스크래치 파일은 워커 전용 폴더에만 둡니다.
- 사건마다: S1(청크별 사실, quote 200자 이내 + para_id) → `python3 scripts/verify_quotes.py s1 --case ROOT-1NN --model claude` → S2 → S3a(10원칙) → S3b(40속성 전수, weak / not_weak / insufficient, 필드 순서 evidence → counter_evidence → decision → reason, 규칙 R1~R10) → `python3 scripts/verify_quotes.py all --case ROOT-1NN --model claude` 통과(s5a_verify.json).
- 실패하면 원인을 고쳐 다시 검증합니다. 코디네이터(당신)가 각 사건의 verify_quotes 를 직접 재실행해 워커 보고를 확인합니다.
- provenance.json 을 파일럿 models/chatgpt/cases/ROOT-001/provenance.json 형식으로 씁니다(execution_mode, 실제 모델명, 날짜, independence, input_prompt_hashes, taxonomy_sha256, source_verification, approved=false).
- S5a 통과 후 `python3 scripts/prepare_s5b_input.py --case ROOT-1NN --model claude --handoff` 로 블라인드 감사 패키지(s5b_blind_input.json, s5b_handoff.md)를 만듭니다. S5b는 직접 하지 않습니다(Gemini가 감사).
- S4(보고서)는 하지 않습니다.
- 사건 단위로 완결해 저장합니다. 중단되면 s5a_verify.json 이 없는 사건부터 이어갑니다.

## 3단계 — 감사 반영 (s5b_audit.json 이 들어온 뒤 다시 불렀을 때)
- route=retry_s3b 항목만 1회 재보완하고 verify_quotes all 을 다시 통과시킵니다. route=s6_queue 는 판정을 유지하고 보고에 표시합니다. 감사 원본(s5b_audit.json)은 덮어쓰지 않고, 변경은 s5b_resolution.json 에 원래 판정·새 판정·사유·근거로 기록합니다.

## 커밋과 보고
- 6건마다, 그리고 끝나면 models/claude/cases/ROOT-1NN/ 만 로컬 커밋합니다. push 없음.
- 보고: 사건별 weak / not_weak / insufficient 수, S5a 통과 여부, (3단계 후) S5b route 집계(pass / retry_s3b / s6_queue), 실패·보류 사건과 사유.
```

---

## 프롬프트 B — Gemini 트랙 (Antigravity)

```text
OPIS holdout 15건(ROOT-101 ~ ROOT-115)을 Gemini 트랙으로 독립 분석해 주세요.

## 작업 위치와 공통 규칙
- 작업 폴더: ~/Documents/opis-test15 (git 브랜치 test15). 모든 명령은 `OPIS_REGISTRY=drive_sources_test15.json` 을 붙여 실행합니다(예: `OPIS_REGISTRY=drive_sources_test15.json python3 scripts/verify_quotes.py all --case ROOT-101 --model gemini`). 원격 저장소가 없으므로 push 하지 않습니다.
- 먼저 AGENTS.md, prompts/decision_rules.md, prompts/S1_facts.md, S2_causes.md, S3a_principles.md, S3b_attributes.md, schemas/*.schema.json, standards/taxonomy.json 을 읽습니다. 산출물 파일 이름과 형식은 파일럿 models/gemini/cases/ROOT-001/ 과 같게 합니다.
- 입력은 data/preprocessed/ROOT-1NN/ (paragraphs.jsonl, chunks.jsonl, meta.json) 만 씁니다. 파일명은 근거로 쓰지 않습니다.
- 독립성: models/claude/, models/chatgpt/, gold/, exports/ 는 열지 않습니다.
- 수정 범위: models/gemini/cases/ROOT-1NN/ 만. prompts/, schemas/, standards/, scripts/, index/ 는 수정 금지.
- 실명 금지, 마스킹 구간 복원 금지, 모든 산출물 approved=false, can_ship=false.

## 1단계 — 분석 (사건마다 순서대로)
1. S1: 청크별 사실 추출. quote 는 원문 문단의 연속 문자열(200자 이내) + para_id. s1_facts.raw.json 저장 후 `python3 scripts/verify_quotes.py s1 --case ROOT-1NN --model gemini`.
2. S2: 검증된 S1 사실만으로 개요·경과·방벽·원인, report_stated / analyst_inferred 구분, why_chain 2단계 이상. s2_causes.json.
3. S3a: 10원칙 판정. s3a_principles.json.
4. S3b: 40속성 전수 판정(weak / not_weak / insufficient). 필드 순서 evidence → counter_evidence → decision → reason, 판정 규칙 R1~R10. s3b_attributes.json.
5. S5a: `python3 scripts/verify_quotes.py all --case ROOT-1NN --model gemini` 통과(s5a_verify.json, s3b_attributes.verified.json). 실패하면 고쳐서 다시 검증합니다.
6. provenance.json: 실행 도구(Antigravity), 실제 모델명·버전, 날짜, independence, input_prompt_hashes(prompts/*.md 의 sha256), taxonomy_sha256, source_verification, approved=false.
7. 감사 패키지: `python3 scripts/prepare_s5b_input.py --case ROOT-1NN --model gemini --handoff`. S5b 감사는 직접 하지 않습니다(Codex가 감사).
- S4(보고서)는 하지 않습니다.
- 사건 하나를 끝까지 저장한 뒤 다음 사건으로 갑니다. 중단되면 s5a_verify.json 이 없는 사건부터 이어갑니다.

## 3단계 — 감사 반영 (s5b_audit.json 이 들어온 뒤)
- route=retry_s3b 항목만 1회 재보완 → verify_quotes all 재통과. route=s6_queue 는 판정 유지. s5b_audit.json 은 덮어쓰지 않고, 변경은 s5b_resolution.json 에 기록합니다.

## 커밋과 보고
- models/gemini/cases/ROOT-1NN/ 만 로컬 커밋. push 없음.
- 보고: 사건별 weak / not_weak / insufficient 수, S5a 통과 여부, S5b route 집계, 실패·보류 사건과 사유.
```

---

## 프롬프트 C — Codex 트랙 (산출물 폴더 이름은 파일럿과 같이 `chatgpt`)

```text
OPIS holdout 15건(ROOT-101 ~ ROOT-115)을 ChatGPT 트랙(Codex 실행)으로 독립 분석해 주세요. 산출물 폴더 이름은 파일럿과 같은 models/chatgpt/ 입니다.

## 작업 위치와 공통 규칙
- 작업 폴더: ~/Documents/opis-test15 (git 브랜치 test15). 모든 명령은 `OPIS_REGISTRY=drive_sources_test15.json` 을 붙여 실행합니다(예: `OPIS_REGISTRY=drive_sources_test15.json python3 scripts/verify_quotes.py all --case ROOT-101 --model chatgpt`). 원격 저장소가 없으므로 push 하지 않습니다.
- 먼저 AGENTS.md, models/chatgpt/README.md, prompts/decision_rules.md, prompts/S1_facts.md, S2_causes.md, S3a_principles.md, S3b_attributes.md, schemas/*.schema.json, standards/taxonomy.json 을 읽습니다. 산출물 형식은 파일럿 models/chatgpt/cases/ROOT-001/ 과 같게 합니다(provenance.json 포함).
- 입력은 data/preprocessed/ROOT-1NN/ 만 씁니다. 파일명은 근거로 쓰지 않습니다.
- 독립성: models/claude/, models/gemini/, gold/, exports/, ~/Documents/opis-chatgpt 는 열지 않습니다. `git diff`·`git status`도 models/chatgpt/ 경로로 한정해 다른 트랙 결과가 화면에 나오지 않게 합니다(파일럿에서 노출 사례가 있었음).
- 수정 범위: models/chatgpt/cases/ROOT-1NN/ 만. prompts/, schemas/, standards/, scripts/, index/ 는 수정 금지.
- 외부 모델 API 호출 없이 이 대화 안에서 분석합니다. 실명 금지, 마스킹 구간 복원 금지, approved=false, can_ship=false.

## 1단계 — 분석 (사건마다 순서대로)
1. S1 → `python3 scripts/verify_quotes.py s1 --case ROOT-1NN --model chatgpt`
2. S2 (검증된 S1 사실만, report_stated / analyst_inferred, why_chain 2단계 이상)
3. S3a (10원칙)
4. S3b (40속성 전수, weak / not_weak / insufficient, 필드 순서 evidence → counter_evidence → decision → reason, R1~R10)
5. S5a: `python3 scripts/verify_quotes.py all --case ROOT-1NN --model chatgpt` 통과
6. provenance.json (execution_mode="Codex 대화 내 ChatGPT 독립 분석; 외부 모델 API 호출 없음", 실제 모델명, 날짜, independence, input_prompt_hashes, taxonomy_sha256, source_verification, approved=false)
7. 감사 패키지: `python3 scripts/prepare_s5b_input.py --case ROOT-1NN --model chatgpt --handoff`. S5b는 직접 하지 않습니다(Claude가 감사).
- S4(보고서)는 하지 않습니다. 사건 단위로 완결 저장, 중단 시 s5a_verify.json 없는 사건부터.

## 3단계 — 감사 반영 (s5b_audit.json 이 들어온 뒤)
- retry_s3b 만 1회 재보완 → verify_quotes all 재통과. s6_queue 는 유지. s5b_audit.json 은 보존, 변경은 s5b_resolution.json 에 기록.

## 커밋과 보고
- models/chatgpt/cases/ROOT-1NN/ 만 로컬 커밋. push 없음.
- 보고: 사건별 weak / not_weak / insufficient 수, S5a 통과 여부, S5b route 집계, 실패·보류 사건과 사유.
```

---

## 프롬프트 D — 교차 블라인드 감사 S5b (감사하는 모델의 **새 대화**에서)

감사 배정: Claude 결과 → **Gemini**(Antigravity 새 대화), Gemini 결과 → **Codex**(새 대화), Codex 결과 → **Claude**(Claude Code 새 대화). `<대상트랙>`에 `claude` / `gemini` / `chatgpt` 중 하나를 넣어 붙여 넣으세요.

```text
OPIS holdout 사건의 S5b 독립 블라인드 감사를 해 주세요. 대상 트랙: <대상트랙>

## 읽을 것 (이것만)
- ~/Documents/opis-test15/prompts/S5b_audit.md
- ~/Documents/opis-test15/schemas/s5_verify.schema.json 의 s5b_blind_audit 부분
- 각 사건의 ~/Documents/opis-test15/models/<대상트랙>/cases/ROOT-1NN/s5b_blind_input.json 과 s5b_handoff.md (ROOT-101 ~ ROOT-115)

## 열지 말 것
- 대상 트랙의 s2_causes.json, s3a_principles.json, s3b_attributes*.json(원래 reason), 다른 트랙 폴더, gold/, exports/. 감사자는 원래 사유를 보지 않습니다.

## 규칙
- S5b_audit.md 의 기준(supports / partial / unsupported / contradicted, overreach, outcome_as_cause, suggested_decision, route=pass / retry_s3b / s6_queue)을 그대로 적용합니다. 새 근거를 찾아 판정하지 않습니다.
- 입력의 모든 속성을 같은 순서로 한 번씩 포함하고 original_decision 을 그대로 복사합니다.
- auditor_mode 에 실제 감사 모델명과 "독립 블라인드 감사(reason 숨김)"를 기록합니다.
- 결과는 사건마다 models/<대상트랙>/cases/ROOT-1NN/s5b_audit.json (case_id, model, auditor_mode, items) 으로 저장합니다. 다른 파일은 만들거나 고치지 않습니다. git 커밋·push 는 하지 않습니다.
- approved=false, can_ship=false 유지.

## 보고
- 사건별 route 집계(pass / retry_s3b / s6_queue)와 감사 범위의 한계.
```

---

## 프롬프트 E — 3-AI 통합과 엑셀 (Claude Code, 세 트랙의 3단계까지 끝난 뒤)

```text
OPIS holdout 15건의 3-AI 결과를 통합하고 엑셀을 만들어 주세요.

- 작업 폴더: ~/Documents/opis-test15 (브랜치 test15), 모든 명령에 `OPIS_REGISTRY=drive_sources_test15.json`.
- 확인: 세 트랙(gemini, claude, chatgpt) × 15건 모두 s3b_attributes.verified.json, s5a_verify.json(passed), s5b_audit.json 이 있는지. 빠진 것이 있으면 목록을 보고하고 멈춥니다.
- 독립성 점검: 각 provenance.json 의 input_prompt_hashes 가 index/test15/protocol_lock.json 과 같은지.
- 실행: python3 scripts/aggregate_3ai.py → python3 scripts/build_excel.py. 결과는 gold/test15/ 와 exports/test15/OPIS_test15_3AI_Master.xlsx.
- 검증: 통합판정 시트 600행(15 × 40), 시트 5개가 파일럿 OPIS_Gold_Benchmarks_3AI_Master.xlsx 와 같은 열 구성인지, build_qlora_dataset.py 가 holdout 에서 거부되는지.
- 엑셀 사본을 ~/Library/CloudStorage/GoogleDrive/내 드라이브/sqw/sllm-qlora-way/data/labels/ 에 복사합니다(폴더가 없으면 만듭니다).
- gold/test15/, exports/test15/ 만 로컬 커밋. push 없음.
- 보고: 등급별 개수(B 확정 weak / B 확정 not_weak / 전문가 검토 / X 마스크), 사건별 weak 확정 수, 전문가_검토큐 행 수, 모델 간 일치율.
```

---

## 그 다음

- 검수자 3~4명이 `전문가_검토큐` 시트의 `전문가_판정`·`전문가_사유`·`검토자`·`검토일`을 채웁니다.
- 검수가 끝나면 Claude Code를 Opus로 바꾸고 `/freeze-eval sllm-qlora-way`를 실행합니다. 이 단계에서 test셋 확정, 채점기, BM25 발췌 조건, 누수 검사, 해시 기록(`eval/FROZEN.md`)을 합니다.
