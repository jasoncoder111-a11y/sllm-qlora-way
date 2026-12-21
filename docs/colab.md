# Colab 무료 + Google Drive 운영

## Drive 폴더 구조 (정본)

```
내 드라이브/sqw/
  <project>/
    data/        train.jsonl valid.jsonl test.jsonl serve.jsonl (raw/는 선택)
    runs/<run_id>/
      status.json  config.resolved.yaml  logs/train_log.jsonl
      checkpoints/checkpoint-<step>/   adapter/   predictions/<split>.jsonl
  hf_cache/      (선택) 모델 캐시
```

- 코드는 Drive에 두지 않는다. 노트북이 GitHub에서 `GIT_REF`를 받아 쓴다(재현성).
- Claude가 결과를 읽는 방법 (편한 순서):
  1. **Google Drive for desktop**으로 `sqw/`를 로컬에 동기화 → Claude Code가 그 경로를 바로 읽음.
  2. claude.ai의 Google Drive 커넥터 (Claude Code에서 claude.ai 계정으로 로그인했을 때).
  3. 노트북 9번 셀 출력을 대화에 붙여 넣기.

## 세션 운영

1. 1번 셀에 PROJECT, RUN_ID 입력. 처음 보는 설정이면 `SMOKE_STEPS = 8`.
2. 위에서부터 실행. 학습은 7번 셀.
3. 끊기면: 런타임 다시 연결 → 1·2·3·(5)·7번. 6번 셀로 이어갈 체크포인트를 확인.
4. `TIME_BUDGET_MIN`이 지나면 저장 후 멈춘다(state `paused_time_budget`). 다음 세션에서 7번을 다시 실행.
5. 끝나면 8번(추론) → 9번 출력을 Claude에게.

## 두 계정과 Drive 공유에 대해

Colab FAQ는 무료 런타임에서 "여러 계정을 써서 접근·자원 사용 제한을 우회하는 것"을 금지한다. 계정이 정지될 수 있으므로 이 저장소는 계정 교대 운영을 지원하지 않는다.

- 괜찮은 쓰임: 다른 사람(또는 다른 계정)과 결과·데이터를 보도록 공유, 협업자가 자기 작업을 자기 계정으로 실행.
- 시간이 모자랄 때의 정상 경로:
  - 재개로 나누기(이 저장소 기본 동작)
  - Kaggle Notebooks 무료 GPU (주간 할당량, 세션 최대 12시간). 산출물은 HF Hub 비공개 저장소나 Kaggle Dataset으로 옮긴다.
  - Colab 컴퓨팅 단위(종량제) 구매 시 L4/A100로 짧게 끝내기
- 공유 폴더를 다른 계정에서 마운트하려면 "공유 문서함"에서 폴더 바로가기를 내 드라이브에 추가해야 `/content/drive/MyDrive/...`로 보인다.

## Kaggle에서 베이스라인 돌리기 (`colab/kaggle_baseline.ipynb`)

- 학습 없는 `b0-*` 추론만 된다. T4 2장에 run을 하나씩 올려 동시에 돌린다. 학습은 아래 `kaggle_train.ipynb`.
- 무료 GPU는 주당 약 30시간, 세션 최대 12시간(2026-12-19 검색한 2차 자료 기준. 남은 시간은 Kaggle 계정 화면에서 확인).
- 데이터: `valid.jsonl`과 `valid_prompt.jsonl`만 비공개 데이터셋으로 올린다. `test.jsonl`은 올리지 않는다.
- 실행은 Save Version → Save & Run All. 결과는 Output의 `results.zip`. 이어하려면 지난 Output을 Add Input으로 붙인다.
- 받은 결과는 Drive `runs/<RUN_ID>/`로 옮긴다(정본은 Drive).

## Kaggle에서 학습하기 (`colab/kaggle_train.ipynb`)

- T4 한 장으로 학습하고(4bit 모델은 여러 장에 나누지 않는다), 끝나면 valid 추론까지 한다.
- 데이터: `train.jsonl`, `valid.jsonl`을 비공개 데이터셋으로 붙인다. 셀 2가 행 수와 sha256 앞 8자리를 보여 준다(PROJECT.md G2 값과 같아야 함).
- 스모크: `SMOKE_STEPS = 8`이면 가장 긴 행부터 8 step, 어댑터로 valid 3행 추론.
- 이어하기: 지난 버전의 Output을 Add Input으로 붙이면 `runs/<RUN_ID>/checkpoints/`에서 이어간다. `results.zip`에는 체크포인트를 넣지 않는다.

## 알려진 문제 (파일럿에서)

| ID | 증상 | 조치 |
|---|---|---|
| I1 | DRIVE_ROOT 자동 찾기 실패 | 경로를 1번 셀에 명시 (`DRIVE_BASE`) |
| I3 | 설치 후 `huggingface_hub` import 오류 | 설치 셀을 HF 로그인보다 먼저. 섞이면 세션 다시 시작 |
| I4 | `prepare_model_for_kbit_training`에서 OOM | 쓰지 않음. gradient checkpointing + `enable_input_require_grads` |

## 변경 기록

- 2026-12-18: 초판. 패키지 버전은 파일럿 2026-12-16 Colab 동작 버전.
