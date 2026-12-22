# AI 작업 규칙 (`opis-gold-benchmarks`)

1. **원본 확인 없는 분석 금지**: 모든 분석은 `sources_local/`에서 SHA-256과 물리 쪽수를 검증하고 `S0` 전처리(`data/preprocessed/ROOT-XXX/paragraphs.jsonl`)를 거친 문단 텍스트만 사용한다. 파일명은 메타데이터 근거로 쓰지 않는다.
2. **단일 `main` 브랜치와 SSOT 유지**: 브랜치 드리프트와 파생 CSV/중복 파일 난립을 금지한다. 모든 정본 표준은 `standards/taxonomy.json`, 정본 스키마는 `schemas/*.schema.json`, 정본 프롬프트는 `prompts/*.md`에만 둔다.
3. **7단계 결정적 파이프라인 (`S0 → S1 → S2 → S3 → S5 → S4 → QLoRA/Excel`)**:
   - `S0` (코드): PDF 해시 검증, `pdftotext` + 한국어 OCR(`tesseract -l kor+eng`) 폴백, `para_id` 부여, 인쇄쪽 오프셋 확정, 청크 분할, 사건 단위 `splits.json` 영구 고정.
   - `S1` (사실 추출): 원문 문단의 연속 문자열 `quote`(200자 이내) + `para_id` 추출. 코드(`verify_quotes.py s1`)가 NFC/공백 정규화 부분 문자열 일치를 강제 검증한다.
   - `S2` (개요·경과·방벽·원인): S1 검증 통과 사실 목록만 입력으로 사용하며 `report_stated` vs `analyst_inferred`를 분리하고 `why_chain`(근본원인 2단계 이상)을 구성한다.
   - `S3a/S3b` (10원칙 → 40속성 전수 판정): `weak` / `not_weak` / `insufficient` 전수 판정, 필드 순서 `evidence → counter_evidence → decision → reason` 준수, 공통 판정 규칙 R1~R10 적용.
   - `S5a/S5b` (자기검증 + 블라인드 LLM 감사): `S5a`가 인용 일치·쪽번호 머리글 덮어쓰기·ID 참조·과잉선정 플래그를 검사하고, `S5b`는 원래 `reason`을 숨긴 블라인드 입력으로 독립 검증한다.
   - `S4a/S4b` (보고서 렌더링): 1~3절(사실·검증 JSON 기반)과 4~6절(교육 창작·기술 참고)을 분리 생성하고 `render_report.py`가 `report.md`와 `report.trace.md`를 결정적으로 렌더링한다.
4. **3-AI 합의 및 전문가 판정 규칙**:
   - Gemini, Claude, ChatGPT 3개 모델이 동일한 S0 전처리 입력으로 독립 분석한다.
   - 1차 통합 판정: 3개 모델 중 `weak` 선정 **2표 이상** → 취약속성 확정(등급 B), **0표** → 비취약 확정(등급 B), **1표** → 전문가 직접 검토(또는 미완료 시 `PENDING_MULTI_AI` 등급 C).
   - 전문가 최종 확정 시 등급 A, `insufficient`/검증 실패/보류는 등급 X(QLoRA 학습 마스크).
5. **사실·창작 분리 및 비난 금지**: 개인 실명을 기재하지 않으며 직책·부서·체계/조건 중심으로 기술한다. 원문의 비공개 마스킹 구간을 임의로 복원·추정하지 않는다.
6. **승인 게이트**: 모든 AI 산출물은 전문가 검토 및 승인 전까지 `approved: false`, `can_ship: false` 상태를 유지한다. 분석 보고서는 현장 작업절차서가 아니다.
7. **원본 PDF 비커밋**: `sources_local/` 및 `*.pdf`는 `.gitignore`로 차단하며 Git 저장소에 커밋하지 않는다.
