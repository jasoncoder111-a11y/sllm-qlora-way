---
name: colab-kit
description: 새 run(스모크, 베이스라인 추론, 학습)을 Colab에서 돌릴 준비. run YAML 작성, LEDGER에 planned 등록, 커밋, 사용자에게 노트북 1번 셀 값과 Drive 준비물을 안내한다.
argument-hint: "<project-name> <run-id> [바꿀 변수]"
---

`$ARGUMENTS` run을 준비한다.

1. PROJECT.md 게이트 확인: 학습 run은 G1 고정 이후만. 처음 쓰는 모델·max_seq·배치 조합이면 먼저 스모크 run(`--max_steps 8`)을 제안한다.
2. `projects/<p>/runs/<run-id>.yaml` 작성: `extends: ../config/base.yaml`, `run.hypothesis`, `run.changes`(변수 하나), `run.expected`. 이전 run과 diff가 변수 하나인지 확인.
3. 시간 어림: 스모크 sec/step이 있으면 `steps × sec/step`. 10시간을 넘으면 세션 몇 번으로 나뉘는지 적는다. 없으면 [추정].
4. T4 메모리 어림을 적는다(7~8B·2048이면 스모크 필수).
5. LEDGER에 `planned` 한 줄 추가. 커밋·푸시(`run: <run-id> planned`). 노트북이 GitHub에서 코드를 받으므로 푸시가 필요하다.
6. 사용자에게 보낼 안내(짧게):
   - 노트북: `colab/train.ipynb` (GitHub에서 Colab으로 열기 링크: `https://colab.research.google.com/github/jasoncoder111-a11y/sllm-qlora-way/blob/main/colab/train.ipynb`)
   - 1번 셀 값: PROJECT, RUN_ID, GIT_REF(커밋 SHA), SMOKE_STEPS, PREDICT_SPLITS
   - Drive 준비물: `sqw/<p>/data/`에 필요한 파일
   - 끝나면 9번 셀 출력을 보내 달라고
