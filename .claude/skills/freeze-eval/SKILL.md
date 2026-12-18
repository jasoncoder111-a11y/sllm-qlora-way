---
name: freeze-eval
description: G1 평가 고정. test/serve셋과 채점기를 만들고 누수 검사 후 해시와 커밋을 FROZEN.md에 기록한다. 학습 run을 만들기 전에 반드시 거친다.
argument-hint: "<project-name>"
---

프로젝트 `$ARGUMENTS`의 평가를 고정한다.

1. PROJECT.md G0가 사용자 확인을 받았는지 본다. 아니면 멈춘다.
2. `eval-designer` 서브에이전트로 평가셋 구성과 `eval/scorer.py`, 채점기 테스트를 만든다.
3. 데이터 경로(Drive 동기화 폴더 또는 사용자 업로드)를 확인하고 `python -m sqw.data`로 형식 검증.
4. `leakage-auditor` 서브에이전트로 독립 검사. 실패면 고치고 다시.
5. 채점기 테스트 통과(`python -m pytest -q`)를 확인.
6. `eval/FROZEN.md` 작성: 날짜, 파일별 `sha256sum`, 예제 수·라벨 분포, 누수 검사 판정, 채점기 커밋.
7. 사용자에게 요약을 보여주고 **승인을 받은 뒤** PROJECT.md G1을 채우고 커밋한다(`G1: freeze eval for <p>`).
8. 이후 test 파일·채점기를 바꿔야 하면 새 버전(v2)으로 다시 고정하고, 이전 점수와 비교하지 않는다고 기록한다.
