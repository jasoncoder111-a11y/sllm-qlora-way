# eval/ (G1 평가)

| 파일 | 역할 |
|---|---|
| `taxonomy.json` | KHNP 10원칙·40속성 정본 (파일럿 `standards/taxonomy.json` 3929427 복사) |
| `excerpt.py` | BM25 속성별 발췌 = 서빙 조건. 파일럿 알고리즘 그대로(파일럿 T-A 935행 입력을 글자 그대로 재현 확인) |
| `build_eval.py` | 확정 정답 + S0 문단 → 평가 JSONL (`--mode serve` 주지표, `--mode oracle` 참고) |
| `scorer.py` | 채점기: micro-F1(주), 형식 준수율, 인용 확보율, 사건 단위 부트스트랩 CI |
| `FROZEN.md` | 고정 기록 (정답 확정 후 `/freeze-eval`이 작성) |

## 서빙 조건 (serve)
- 질의 = `속성코드 + 속성명 + 정의`, 사건 안 문단만 BM25(k1 1.5, b 0.75)로 정렬, 추정 1,536~2,048토큰까지.
- 정답 근거 문단을 앞에 넣지 않는다. 길이 자르기는 정답 길이와 무관(출력 예약 512 고정).
- 파일럿 38건에 적용해 본 값(참고): 양성 144건 중 정답 근거 문단이 **하나라도** 발췌에 든 비율 62%, **모두** 든 비율 20%.

## 실행
```bash
python projects/sllm-qlora-way/eval/build_eval.py --labels labels_test15.jsonl \
  --paragraphs <opis-test15>/data/preprocessed --mode serve --out <Drive>/sqw/sllm-qlora-way/data/test.jsonl
python -m sqw.score projects/sllm-qlora-way/eval/scorer.py <predictions.jsonl> --out projects/sllm-qlora-way/metrics/<run>_test.json --by category
```
평가 JSONL은 Drive(`sqw/sllm-qlora-way/data/`)에 두고, 고정할 때 SHA-256을 `FROZEN.md`에 적는다.
