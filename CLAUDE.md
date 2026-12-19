# CLAUDE.md: sllm-qlora-way

도메인 특화 sLLM을 QLoRA로 만드는 작업을 **사용자와 Claude가 함께** 반복 가능하게 하는 저장소다.
설명은 한국어로, 간단명료하게 한다.

## 역할 분담

| 누가 | 하는 일 |
|---|---|
| 사용자 | 업무·정답 판단(도메인 전문가), Colab 실행, Drive 관리, 승인 |
| Claude | 데이터 가공·검증, 평가셋·채점기, run 설정, Colab 노트북, 로컬 채점·분석, 기록 |
| GPU 작업 | Colab 무료 T4에서만. Claude 쪽(로컬/클라우드)에는 GPU가 없다고 가정 |

## 작업 시작 시 항상

1. `projects/<p>/PROJECT.md`(상태·결정)와 `projects/<p>/runs/LEDGER.md`(실험 원장)를 읽는다.
2. 현재 게이트를 확인하고, 그 게이트의 일만 한다. 게이트를 건너뛰려면 사용자 승인을 받는다.
3. 끝날 때 PROJECT.md의 "상태"와 LEDGER를 갱신한다. 세션 기억은 사라지고 파일만 남는다.
4. 작업 단위가 끝날 때마다(결정, 산출물, 실행 결과, 정정) `projects/<p>/HISTORY.md` 맨 아래에 항목을 덧붙인다. 지난 항목은 고치지 않고, 파일이 없으면 만든다.

## 단계와 게이트 (자세한 기준: `docs/process.md`)

G0 업무 정의 → G1 평가 고정 → G2 데이터 → G3 베이스라인 → G4 스모크 → G5 학습 → G6 평가·오류분석 → G7 반복 → G8 배포

- **평가가 학습보다 먼저다.** G1(test·serve셋, 채점기, 누수 검사)을 고정하기 전에는 학습 run을 만들지 않는다.
- **test는 최종 1회.** 비교·튜닝은 valid로만. test 채점은 사용자 승인 후.
- **서빙 조건으로 평가.** 실제 사용 때 입력이 만들어지는 방식(검색 발췌 등) 그대로 만든 serve셋을 따로 둔다.
- **베이스라인 먼저.** 학습 전 베이스 모델(+프롬프트) 점수가 없으면 학습 효과를 말하지 않는다. 프롬프트만 개선한 `b0-<key>-prompt`로 "파인튜닝이 필요한가"부터 답한다.
- **메트릭은 작업 유형으로.** A 정답 명확 → 일치·F1, B 자유 생성 → Judge, C 고위험 → 사람 검증. 결과 메트릭과 함께 효율(sec·토큰)을 기록한다.
- **LLM-as-Judge는 사람이 먼저.** 사람 라벨 10~20개 → 루브릭 → Judge 프롬프트 → 일치율 확인 후에만 쓴다. 이진/3단계 점수, 학생·데이터 생성 모델과 다른 계열, 위치 바꿔 재확인.
- **배포 형태 그대로 재평가.** 병합·양자화 후 점수가 달라질 수 있으니 G8에서 배포 산출물로 valid·serve를 다시 잰다.

## 실험 규칙

- run 하나 = `projects/<p>/runs/rNNN-<짧은이름>.yaml` 하나. base 대비 **변수 하나만** 바꾼다.
- run 파일에 `hypothesis`, `changes`, `expected`를 학습 전에 쓴다(사전 등록). LEDGER에 planned로 먼저 올린다.
- 숫자는 산출 파일(`metrics/*.json`, `status.json`, `train_log.jsonl`)에서만 옮긴다. 기억이나 추정으로 쓰지 않는다. 추정이면 [추정]이라고 쓴다.
- 모델·환경을 동시에 여러 개 벌이지 않는다. 베이스 모델은 G3에서 1~2개로 좁힌다.

## 대상 모델 (자세히: `docs/models.md`)

- 후보 3종: `gemma4-e4b`(Apache-2.0), `qwen3-8b`(Apache-2.0), `exaone3.5-7.8b`(**비상업 1.1-NC**). 프리셋은 `configs/models/`.
- run 설정은 `extends: [../config/base.yaml, ../../../configs/models/<key>.yaml]`로 모델을 명시한다. 모델을 바꾸는 run은 그 자체가 "변수 하나"다.
- G3에서 셋 다 `b0-<key>` 베이스라인 추론 → 1~2개로 좁힌 뒤 학습. 셋 다 학습하지 않는다.
- 계열별 함정은 `src/sqw/models.py`가 처리한다: Qwen3 `enable_thinking=False`(학습·추론 동일), EXAONE 리비전 고정·Llama 코드로 로드(원격 코드는 생성이 틀어짐), Gemma 4 멀티모달 타워 제거·PLE CPU 배치. 새 계열을 넣을 때는 이 파일에 추가하고 스모크로 확인한다.

## Colab 무료 제약과 규칙 (자세히: `docs/colab.md`)

- T4 15GB, fp16(bf16 불가), 세션 최대 12시간이며 그 전에 끊길 수 있다. 유휴 시 종료.
- 그래서: 체크포인트를 Drive run 폴더에 자주 저장(`save_every_steps`, 10~20분 간격), 같은 셀 재실행으로 재개, `--time_budget_min`으로 한도 전에 저장 후 멈춤.
- 7~8B 모델은 max_seq 2048, 배치 1×누적 8이 T4 기준선. 처음 보는 모델·설정은 반드시 G4 스모크(`--max_steps 8`)로 메모리와 sec/step을 먼저 잰다.
- 노트북은 `colab/make_notebook.py`로만 만든다. `train.ipynb`를 직접 고치지 않는다.
- **여러 Google 계정으로 사용 한도를 우회하는 운영은 설계하지 않는다.** Colab 정책(FAQ)이 "using multiple accounts to work around access or resource usage restrictions"를 금지한다. Drive 폴더 공유는 결과 공유·협업 용도로만 쓴다. 시간이 모자라면 재개로 나눠 돌리거나, Kaggle 무료 GPU나 Colab 유료 컴퓨팅 단위를 쓴다.

## 데이터·보안

- 데이터와 산출물(어댑터, 체크포인트, 예측)은 Drive가 정본. Git에는 코드·설정·채점기·기록·작은 metrics JSON만.
- 데이터 형식: `src/sqw/data.py` 머리말. 모든 예제에 `group`(원천 단위)을 둔다. 분할·누수 검사는 group 기준.
- 토큰·비밀번호·개인정보를 파일이나 커밋에 넣지 않는다. HF 토큰은 Colab 보안 비밀(`HF_TOKEN`)에만.
- 라벨은 사용자가 승인하기 전까지 초안이다. 승인 규칙(예: AI 3개 중 2개 합의는 정답, 나머지는 사람 검수)은 PROJECT.md에 프로젝트별로 적는다. 정답마다 `meta.source`(`ai_draft` / `ai_consensus` / `human`)와 `meta.generator`(모델 또는 표)를 남긴다. AI 합의 정답도 일부 표본을 사람이 확인하고, 검수자끼리 공통 항목으로 일치율을 잰다. 생성 모델 약관(예: 출력으로 경쟁 모델 개발 금지)을 PROJECT.md G2에 적는다.
- 평가 예제에는 `meta.category`(필요하면 difficulty, edge_case)를 둔다. `sqw.score --by category`로 유형별 점수를 본다.
- 프롬프트는 고정 지침을 앞(system), 바뀌는 발췌·질문을 뒤(user)에 둔다.

## 교재 근거

- 멀티캠퍼스 "LLM 파인튜닝 마스터" 10·11·13·14·15·16장 대조 결과와 쪽수: `docs/textbook.md`.
- 교재와 파일럿이 다르면 파일럿에서 검증된 쪽이 기본값, 교재 권고는 G7 후보(변수 하나)로 시험한다.
- G7 처방 순서: 데이터 품질 → 서빙 입력 맞추기(RAFT) → 데이터 양·분포 → 형식 → 망각 대응 → 하이퍼파라미터 → (SFT 한계일 때) Rejection Sampling·DPO. 자세히 `docs/process.md`.

## Colab ↔ Claude 주고받기

1. Claude: run 설정 작성·커밋 → 사용자에게 "노트북 1번 셀 값"을 알려준다.
2. 사용자: Colab 실행 → 9번 셀 출력을 붙여 넣거나, Drive 동기화 폴더 경로를 알려준다.
3. Claude: `/log-run`으로 채점(`python -m sqw.score`), LEDGER·PROJECT.md 갱신, 다음 run 제안(`/next-experiment`).

## 명령

```bash
pip install -e ".[dev]"                       # 로컬 (GPU 불필요)
python -m sqw.data <files...>                 # 형식 검증·길이 통계
python -m sqw.split all.jsonl --out_dir data  # group 단위 분할
python -m sqw.leakage data/train.jsonl data/valid.jsonl data/test.jsonl
python -m sqw.score projects/<p>/eval/scorer.py <predictions.jsonl> --out projects/<p>/metrics/<run>_<split>.json [--by category]
python colab/make_notebook.py                 # 노트북 재생성
python -m pytest -q                           # 테스트
```

## 저장소 지도

- `src/sqw/`: data, split, leakage, models, train, predict, score, runstate
- `configs/models/`: 모델 프리셋 3종
- `projects/_template/`: 새 프로젝트 틀 (`/new-project`로 복사)
- `colab/`: 노트북 생성기와 `train.ipynb`
- `docs/process.md`: 게이트별 완료 기준·G7 처방·하이퍼파라미터 / `docs/colab.md`: Colab·Drive 운영 / `docs/models.md`: 모델 비교·주의 / `docs/textbook.md`: 교재 대조표
- `.claude/agents/`: 서브에이전트 / `.claude/skills/`: 반복 절차 / `.mcp.json`: MCP

## 서브에이전트를 쓰는 때

- `leakage-auditor`: G1 고정 직전, 새 데이터 추가 때. 작성자와 다른 눈으로 독립 검사.
- `eval-designer`: G1 평가셋·채점기 설계.
- `data-curator`: G2 원천 → JSONL 변환·검증.
- `experiment-analyst`: G6 결과 비교·오류 분석.
- `colab-doctor`: Colab 오류 로그 진단.
비용이 크므로 단순 작업은 직접 한다. 서브에이전트 결과의 숫자는 파일로 다시 확인한다.
