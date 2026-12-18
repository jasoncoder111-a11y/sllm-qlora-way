---
name: next-experiment
description: 지금까지의 LEDGER와 오류 분석을 보고 다음 run 하나를 제안한다. 무엇을 바꿔 볼지 정할 때 사용.
argument-hint: "<project-name>"
---

`$ARGUMENTS`의 다음 실험을 정한다.

1. LEDGER 전체와 최근 run의 분석(없으면 `experiment-analyst` 호출)을 읽는다.
2. 성공 기준까지 남은 거리를 한 줄로.
3. 후보 처방을 최대 3개 만들고 docs/process.md 우선순위(데이터 품질 > 데이터 양·분포 > 형식 > 하이퍼파라미터)로 정렬. 각 후보에 기대 효과, 비용(Colab 시간), 근거(오류 유형·개수).
4. 1개를 추천한다. 이미 기각된 변수 조합은 다시 제안하지 않는다(LEDGER 확인).
5. 성공 기준을 valid에서 충족했고 더 나아질 근거가 약하면 "test 1회 채점(G8) 승인 요청"을 추천한다.
6. 사용자가 고르면 `/colab-kit`으로 넘어간다.
