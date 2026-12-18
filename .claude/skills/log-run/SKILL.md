---
name: log-run
description: Colab에서 돌린 run 결과(9번 셀 출력, Drive 동기화 폴더의 status.json·train_log·predictions)를 받아 로컬 채점하고 LEDGER와 PROJECT.md를 갱신한다.
argument-hint: "<project-name> <run-id> [결과 경로]"
---

`$ARGUMENTS` 결과를 기록한다.

1. 결과 위치 찾기: 인자로 준 경로 → Drive 동기화 폴더(`.../sqw/<p>/runs/<run-id>/`) → 대화에 붙여 넣은 출력. 어디에도 없으면 무엇이 필요한지 한 줄로 요청.
2. `status.json`의 state 확인: `trained`가 아니면(paused/failed) 이어 실행 방법 또는 `colab-doctor` 진단을 안내하고 멈춘다.
3. 채점: `python -m sqw.score projects/<p>/eval/scorer.py <predictions/valid.jsonl> --out projects/<p>/metrics/<run-id>_valid.json --by category`. serve·regress도 있으면 같은 방식(regress는 `eval/regress_scorer.py`). test는 사용자 승인 기록이 있을 때만.
4. train_log에서 최저 eval_loss step, 마지막 train loss, peak_mem_gb, 세션 수를 뽑는다.
5. LEDGER 해당 줄 채우기: 상태, valid 주지표, 비교 대상 대비(+/-), 판단(채택/기각/보류).
6. 스모크였다면 sec/step과 peak_mem을 PROJECT.md와 docs/process.md 시간 계산 참고값에 반영.
7. 커밋(`log: <run-id> <주지표>`). 숫자는 파일에서 그대로.
8. 비교가 필요하면 `experiment-analyst`를 부르고, 그 결론을 `/next-experiment`로 넘긴다.
