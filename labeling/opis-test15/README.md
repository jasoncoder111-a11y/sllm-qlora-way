# OPIS Gold Benchmarks (`opis-gold-benchmarks`)

공개 OPIS 원전 사건조사보고서 38건(1994~2025)을 기반으로 한 **KHNP 안전문화 10원칙·40속성 원인분석 보고서**, **3-AI 교차 검증 매트릭스(사람용 Excel)**, **Gemma 4 QLoRA 학습용 골드 샘플(JSONL)** 구축 저장소입니다.

## 설계 배경
기존 단일 프롬프트 및 다중 브랜치 관리 과정에서 확인된 한계(인용 검증 부재, 과잉선정, 사실/창작 혼재, PDF 해시 미확인, 브랜치 드리프트)를 해소하기 위해, **검증된 JSON에서 보고서(`report.md`)와 QLoRA 학습 샘플을 결정적으로 렌더링하는 7단계 파이프라인**을 적용합니다.

## 7단계 파이프라인
1. **S0 전처리 (결정적 코드)**: Drive 중복 제외 38건 PDF 다운로드 → SHA-256·물리 쪽수 검증 → 페이지별 텍스트 추출/한국어 OCR → `para_id` 및 `PDF/인쇄쪽/§절` 머리글 고정 → 약 6,000토큰 청크 분할 → 사건 단위 `splits.json` 고정.
2. **S1 사실 추출**: 청크별 원문 `quote`(200자 이내) + `para_id` 추출 및 부분 문자열 일치 검증(`verify_quotes.py s1`).
3. **S2 개요·경과·방벽·원인**: 검증된 S1 사실만으로 장벽분석 + 5-Why 도출(`report_stated` vs `analyst_inferred`).
4. **S3a/S3b 10원칙 → 40속성 전수 판정**: 40속성 전부에 대해 `weak` / `not_weak` / `insufficient`와 근거 인용, 반증, 사유를 구조화.
5. **S5a/S5b 자기검증 및 블라인드 감사**: 결정적 인용·쪽번호 덮어쓰기 검증(`S5a`) + 원래 `reason`을 숨긴 독립 LLM 감사(`S5b`).
6. **S4a/S4b 교육용 보고서 렌더링**: 사실 블록(1~3절)과 교육 창작 블록(4~6절)을 분리 생성 후 `render_report.py`로 `report.md` (A4 5장 / 한글 약 6,000자 이상) 및 `report.trace.md` 생성.
7. **S6 3-AI 통합 · QLoRA · Excel 내보내기**:
   - **3-AI 통합 규칙**: 3개 모델(Gemini · Claude · ChatGPT) 모두 유효할 때 `weak >= 2` → 취약 확정, `0`이고 명시적 비취약 2표 이상 → 비취약 확정, `1` → 전문가 직접 검토. `insufficient`는 비취약 표로 세지 않으며, 근거 부족 다수·검증 실패·미해결 감사 이견은 X 등급으로 마스크한다. 실제 미제출만 다중 AI 대기로 표시한다. 상세 적용 순서는 `prompts/S6_adjudication.md`에 둔다.
   - **QLoRA 학습 매핑**: `T-A`(속성 판정, max_seq 3,072 예산, BM25 발췌 1,536~2,048토큰), `T-P`(원칙 판정), `T-C`(`report_stated` 원인), `T-F`(사실 추출). 토론·시나리오·실천과제는 학습 제외.
   - **사람용 마스터 엑셀**: `exports/OPIS_Gold_Benchmarks_3AI_Master.xlsx` (5시트, 1,520행, 실시간 3-AI 투표 수식 및 전문가 판정 입력 열 포함).

## 디렉터리 구조
- `standards/`: KHNP 10원칙 40속성 정본 (`taxonomy.json`, `taxonomy.md`)
- `schemas/`: 단계별·QLoRA JSON 스키마
- `prompts/`: S1~S6 시스템/유저 프롬프트 및 R1~R10 판정 규칙
- `index/`: 38건 Drive 매핑, S0 manifest, 고정 `splits.json`, 진행 현황
- `data/preprocessed/`: 사건별 `meta.json`, `paragraphs.jsonl`, `chunks.jsonl`
- `models/{gemini,claude,chatgpt}/cases/`: 모델별 구조화 JSON 및 `report.md`
- `gold/`: `consensus/`(3-AI 통합 매트릭스·전문가 큐) 및 `qlora/`(JSONL 학습셋)
- `exports/`: 마스터 Excel (`.xlsx`) 및 CSV
- `scripts/` & `tests/`: 결정적 파이프라인 스크립트 및 단위 테스트

> [!NOTE]
> 모든 AI 분석 결과 및 교육용 보고서는 전문가 승인 전까지 `approved: false`, `can_ship: false` 상태를 유지하며, KINS 공식 조사결과나 한수원 공식 평가, 현장 작업절차서가 아닙니다.
