---
description: Claude 트랙 OPIS 사건 배치 처리 (S1→S5→S4, 워커 2명 + 블라인드 감사)
argument-hint: "[대상 사건, 예: ROOT-002~ROOT-038 또는 ROOT-002,ROOT-003] (생략 시 Claude 미완료 전체)"
---

AGENTS.md와 Claude 트랙 ROOT-001 결과(`models/claude/cases/ROOT-001/`)를 기준으로 다음 사건을 처리해 주세요.

대상: $ARGUMENTS
(비어 있으면 `models/claude/cases/`에 `report.md`가 없는 사건 전체)

## 작업 규칙

1. **워커 배정**: 분석 서브에이전트 워커 2명(A, B)을 띄워 대상 사건을 나눠 배정한다(OCR 사건과 장문 사건은 두 워커에 분산). 각 워커는 `models/claude/cases/` 아래 자기에게 배정된 ROOT 폴더만 수정한다.
   - **워커별 임시 폴더**: 스크립트·중간 파일은 세션 스크래치패드 아래 워커 전용 폴더(`wA/`, `wB/`)에만 둔다. 블라인드 감사자는 `audit/`를 쓴다. 공용 이름(`s1lib.py` 등)을 스크래치패드 최상위에 만들지 않는다.
   - **진행 순서(3단계)**: ① 워커가 S1→S5a와 블라인드 입력 생성까지 → ② 별도 감사 서브에이전트가 S5b → ③ 같은 워커를 이어서 불러(SendMessage) retry 재보완과 S4/렌더링. 코디네이터는 각 단계 후 `verify_quotes.py all`, `render_report.py`를 직접 재실행해 워커 보고를 검증한다.
2. **독립성**: 3-AI 독립 판정을 위해 `models/gemini/`, `models/chatgpt/` 산출물은 열지 않는다. 입력은 `data/preprocessed/ROOT-XXX/`만 사용한다. 파일명은 메타데이터 근거로 쓰지 않는다.
3. **분석 단계**: 사건마다 S1 → S2 → S3a/S3b → S5a(`python3 scripts/verify_quotes.py all --case ROOT-XXX --model claude`)를 통과시킨다. 실패하면 원인을 고쳐 다시 검증한다.
4. **블라인드 감사**: 워커와 별도의 감사 서브에이전트가 `prepare_s5b_input.py --model claude` 출력과 `prompts/S5b_audit.md`만 읽고 S5b를 수행한다(원래 reason·S2·S3 파일 열람 금지). 결과는 `s5b_audit.json`(`case_id, model, auditor_mode, items`)으로 저장한다. `retry_s3b` 항목은 1회 재보완 후 S5a를 다시 검증한다. `s6_queue` 항목은 판정을 유지하고 보고에 표시한다.
5. **보고서**: S4a/S4b 작성 후 `render_report.py --model claude`로 공백 제외 6,000자 이상의 `report.md`와 `report.trace.md`를 생성한다. 가상 시나리오에는 호기명·발생일을 쓰지 않고, 어디에도 실명을 쓰지 않으며, 마스킹 구간은 복원하지 않는다.
6. **체크포인트**: 6건 완료할 때마다 중간 검증 후 로컬 커밋을 허용한다. 커밋 대상은 해당 사건 폴더뿐이다. push는 하지 않는다.
   - `gold/`, `exports/`, `index/progress.json`은 Gemini 배치(Antigravity)와 공유되므로 커밋하지 않는다. Gemini 배치가 끝난 뒤 한 번에 다시 생성해 커밋한다.
7. **마무리**: 전체 완료 후 `aggregate_3ai.py`, `build_qlora_dataset.py`, `build_excel.py`, `index/progress.json` 갱신(Claude 항목만, 파일 상태 기준), 단위 테스트(`python3 -m unittest tests.test_pipeline`, 6/6)를 재실행하고 다음을 보고한다.
   - 사건별 weak 수와 S5b route 집계(pass / s6_queue / retry_s3b)
   - 실패하거나 보류된 사건과 사유
8. **승인 게이트**: 모든 산출물은 `approved=false`, `can_ship=false`를 유지한다. push는 보고 후 승인을 받았을 때만 한다.
9. **할당량**: 사용량 한도에 걸릴 수 있으므로 사건 단위로 완결해 저장한다. 중단되면 다음 실행에서 `report.md`가 없는 사건부터 이어간다.
