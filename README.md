# sllm-qlora-way

도메인 업무에 특화된 sLLM을 **QLoRA**로 만드는 과정을, 사람과 Claude가 같이 반복할 수 있게 정리한 저장소.
GPU는 **Colab 무료(T4)**, 데이터·산출물은 **Google Drive**, 코드·설정·기록은 **Git**.

## 흐름

```
G0 업무 정의 → G1 평가 고정 → G2 데이터 → G3 베이스라인 → G4 스모크 → G5 학습 → G6 분석 → G7 반복 → G8 배포
 /new-project   /freeze-eval   /build-dataset   /colab-kit ──(Colab 실행)──> /log-run → /next-experiment
```

## 시작하기

1. 이 폴더에서 `claude` 실행 → `/new-project opis-safety`처럼 이름과 함께 입력 (또는 "새 프로젝트 시작하자"라고 말해도 됨).
   - `/`만 치면 목록이 뜬다. 안 보이면 `/reload-skills`, 그래도 안 되면 터미널에서 `claude plugin validate .claude/skills`.
2. Drive에 `내 드라이브/sqw/<이름>/data/` 폴더를 만든다.
3. Claude가 안내하는 대로 평가 고정 → 데이터 → Colab 실행 → 결과 전달을 반복.

## 구성

| 경로 | 내용 |
|---|---|
| `CLAUDE.md` | Claude가 항상 따르는 규칙 |
| `.claude/skills/` | 반복 절차 6개 (`/new-project`, `/freeze-eval`, `/build-dataset`, `/colab-kit`, `/log-run`, `/next-experiment`) |
| `.claude/agents/` | 서브에이전트 5개 (eval-designer, data-curator, leakage-auditor, experiment-analyst, colab-doctor) |
| `.mcp.json`, `docs/mcp.md` | Hugging Face MCP, Drive 연결 방법 |
| `configs/models/`, `docs/models.md` | 대상 모델 3종 프리셋 (Gemma 4 E4B, Qwen3-8B, EXAONE-3.5-7.8B) |
| `src/sqw/` | 데이터 검증·분할·누수 검사·학습(재개)·추론·채점 |
| `colab/` | 노트북 생성기와 `train.ipynb` |
| `projects/_template/` | 프로젝트 틀 (PROJECT.md, base.yaml, LEDGER.md, scorer.py) |
| `docs/` | 게이트 기준, Colab·Drive 운영, 교재 대조표(`docs/textbook.md`) |

## Colab 열기

https://colab.research.google.com/github/jasoncoder111-a11y/sllm-qlora-way/blob/main/colab/train.ipynb
