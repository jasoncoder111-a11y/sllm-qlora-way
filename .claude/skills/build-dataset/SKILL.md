---
name: build-dataset
description: G2 학습 데이터 구축이나 보강. 원천 자료를 chat JSONL로 변환하는 스크립트를 만들고 검증·분할·통계·누수 검사를 한다.
argument-hint: "<project-name> [원천 경로나 보강할 유형]"
---

`$ARGUMENTS`의 학습 데이터를 만든다.

1. PROJECT.md(G0 출력 형식)와 `eval/FROZEN.md`(test group 목록)를 읽는다. G1이 고정되지 않았으면 멈추고 `/freeze-eval`을 안내한다.
2. 원천 자료 구조를 표본 3개로 파악하고 변환 규칙을 사용자에게 5줄 이내로 확인받는다(처음 한 번만).
3. `data-curator` 서브에이전트에게 맡긴다: `projects/<p>/data/build_<이름>.py` 작성·실행, 검증, 통계.
4. 분할: test group은 고정된 것을 제외하고 `python -m sqw.split`으로 train/valid만 나눈다(`--ratios train=0.85,valid=0.15`).
5. `python -m sqw.leakage train valid test serve`. 실패면 고친다.
5-1. 보고에 넣는다: `meta.category` 분포(train/valid/test), AI 생성 비율과 생성 모델, max_seq_len 초과 수. 프롬프트만 개선한 베이스라인을 쓸 거면 `valid_prompt.jsonl`도 같은 스크립트로 만든다(few-shot은 train에서만).
6. PROJECT.md G2 절과 "결정 기록"을 갱신. 데이터 파일은 커밋하지 않고 Drive에 올리도록 안내(경로 명시). 스크립트와 splits.json은 커밋.
