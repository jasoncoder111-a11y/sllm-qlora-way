# 단계별 완료 기준 (게이트)

각 게이트는 "산출물"이 있고 "통과 조건"을 만족해야 다음으로 간다. 통과하면 PROJECT.md "상태"와 "결정 기록"에 날짜와 함께 적는다.
파일럿(opis-gold-benchmarks)에서 겪은 문제를 막도록 순서를 정했다: 평가를 늦게 함, 누수를 사후 발견, 골드 버전 혼재, 모델·환경 과다 병행, 승인 전 라벨 사용.

| 게이트 | 산출물 | 통과 조건 | 담당 |
|---|---|---|---|
| G0 업무 정의 | PROJECT.md G0 절 | 입력·출력 형식, 주지표와 목표값, 서빙 조건이 한 줄씩 적혀 있음. "왜 파인튜닝인가" 답이 있음 | 사용자 결정, Claude 초안 |
| G1 평가 고정 | `eval/scorer.py`, Drive `data/test.jsonl`·`serve.jsonl`, `eval/FROZEN.md` | test는 group 단위로 분리, 전문가 승인 라벨, 누수 검사 통과(`leakage-auditor`), 해시와 커밋 기록 | eval-designer → leakage-auditor → 사용자 승인 |
| G2 데이터 | Drive `data/train.jsonl`·`valid.jsonl`, `data/splits.json`, 생성 스크립트 | `sqw.data` 오류 0, 길이 p95 ≤ max_seq_len, 라벨 분포 기록, test와 누수 없음 | data-curator |
| G3 베이스라인 | `metrics/b0-<model>_valid.json` | 후보 모델(최대 2~3개) 학습 전 점수. 1~2개로 좁힘 | Claude + Colab 추론 |
| G4 스모크 | `r000-smoke` status | T4에서 OOM 없음, peak_mem·sec/step 기록, 끊고 재실행 시 재개 확인 | 사용자 실행 |
| G5 학습 | `rNNN` run 폴더 | 사전 등록한 run만. 한 번에 변수 하나 | 사용자 실행, Claude 설정 |
| G6 평가·오류분석 | `metrics/rNNN_valid.json`, 오류 분류 표 | 베이스라인 대비 차이, 오류 유형 상위 3개와 예시 | experiment-analyst |
| G7 반복 | 다음 run 계획 | 오류 유형에 맞는 처방 하나(데이터 보강 > 하이퍼파라미터) | Claude 제안, 사용자 결정 |
| G8 배포 | 병합/양자화 모델, test·serve 최종 점수 | test 1회 채점이 성공 기준 충족, serve셋 점수 기록, 사용자 승인 | 사용자 승인 |

## 반복할 때 우선순위

1. 데이터 품질(라벨 오류, 형식 불일치, 서빙 입력과의 차이)
2. 데이터 양·분포(약한 유형 보강)
3. 프롬프트 형식·출력 스키마
4. 하이퍼파라미터(lr, epochs, r) — 위 셋을 해본 뒤에

## 시간 계산 (T4 무료)

- 스모크에서 잰 sec/step × 총 step = 학습 시간. 10시간을 넘으면 run을 세션 여러 번에 나눠 재개한다.
- 예: 파일럿 Gemma 4 E4B, max_seq 2048, 유효 배치 8 → 5.1 sec/iter [실측, 파일럿 2026-12-16].
