# data/

- 원천 데이터와 학습 JSONL은 **Git에 올리지 않는다** (`.gitignore`). 정본은 Drive `sqw/<project>/data/`.
- Git에는 이 README, 생성 스크립트, `splits.json`(group 목록)만 둔다.
- 형식: `src/sqw/data.py` 맨 위 설명 참고. 검증: `python -m sqw.data data/*.jsonl`
