# 실험 원장

한 run = 한 줄. 계획할 때 줄을 만들고(상태 planned), 결과가 오면 채운다. 숫자는 `metrics/` 파일에서만 옮긴다.

| run_id | 모델 | 날짜 | 가설 / 바꾼 변수 | 상태 | valid 주지표 | 비교 대상 대비 | 판단 | 비고 |
|---|---|---|---|---|---|---|---|---|
| b0-gemma4-e4b | gemma4-e4b | | 베이스라인 | planned | | | | |
| b0-qwen3-8b | qwen3-8b | | 베이스라인 | planned | | | | |
| b0-exaone3.5-7.8b | exaone3.5-7.8b | | 베이스라인 | planned | | | | 비상업 라이선스 |
| b0-qwen3-8b-prompt | qwen3-8b | | 프롬프트만 개선(선택) | planned | | b0-qwen3-8b 대비 | | 예시 |
| r000-smoke | qwen3-8b | | 파이프라인 시험 | planned | | | | |
