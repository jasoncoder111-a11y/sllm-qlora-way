# 단계별 완료 기준 (게이트)

각 게이트는 "산출물"이 있고 "통과 조건"을 만족해야 다음으로 간다. 통과하면 PROJECT.md "상태"와 "결정 기록"에 날짜와 함께 적는다.
파일럿(opis-gold-benchmarks)에서 겪은 문제를 막도록 순서를 정했다: 평가를 늦게 함, 누수를 사후 발견, 골드 버전 혼재, 모델·환경 과다 병행, 승인 전 라벨 사용.

| 게이트 | 산출물 | 통과 조건 | 담당 |
|---|---|---|---|
| G0 업무 정의 | PROJECT.md G0 절 | 입력·출력 형식, 작업 유형(A/B/C), 주지표와 목표값, 서빙 조건이 한 줄씩 적혀 있음. "왜 파인튜닝인가"에 프롬프트·RAG 대안 검토가 있음 | 사용자 결정, Claude 초안 |
| G1 평가 고정 | `eval/scorer.py`, Drive `data/test.jsonl`·`serve.jsonl`, `eval/FROZEN.md` | test는 group 단위로 분리, 전문가 승인 라벨, 예제마다 `meta.category`, 누수 검사 통과(`leakage-auditor`), 해시와 커밋 기록. LLM-as-Judge를 쓰면 사람 라벨과 일치율 기록 | eval-designer → leakage-auditor → 사용자 승인 |
| G2 데이터 | Drive `data/train.jsonl`·`valid.jsonl`, `data/splits.json`, 생성 스크립트 | `sqw.data` 오류 0, 길이 p95 ≤ max_seq_len, 라벨 분포 기록, test와 누수 없음, AI 생성분은 `meta.generator`와 약관 기록 | data-curator |
| G3 베이스라인 | `metrics/b0-<model>_valid.json` (+ 선택 `b0-<model>-prompt`) | 후보 모델(최대 2~3개) 학습 전 점수. 개선 프롬프트(지침·few-shot)판도 1회 재서 "프롬프트만으로 되는가"에 답함. 1~2개로 좁힘 | Claude + Colab 추론 |
| G4 스모크 | `r000-smoke` status | T4에서 OOM 없음, peak_mem·sec/step 기록, 끊고 재실행 시 재개 확인 | 사용자 실행 |
| G5 학습 | `rNNN` run 폴더 | 사전 등록한 run만. 한 번에 변수 하나 | 사용자 실행, Claude 설정 |
| G6 평가·오류분석 | `metrics/rNNN_valid.json`, 오류 분류 표 | 베이스라인 대비 차이, `--by category` 유형별 점수, 오류 유형 상위 3개와 예시, (있으면) `regress` 점수 하락 여부 | experiment-analyst |
| G7 반복 | 다음 run 계획 | 오류 유형에 맞는 처방 하나(데이터 보강 > 하이퍼파라미터) | Claude 제안, 사용자 결정 |
| G8 배포 | 배포 형태(어댑터 / 병합 / 양자화 포맷) 결정, test·serve 최종 점수 | **배포할 형태 그대로** valid·serve를 다시 채점해 학습 때와 차이 기록, 효율(sec·토큰) 기록, test 1회 채점이 성공 기준 충족, 생성 모델 약관·모델 라이선스 확인, 사용자 승인 | 사용자 승인 |

## 반복할 때 우선순위 (G7 처방)

근거 쪽수는 `docs/textbook.md`. 위에서부터, 한 run에 하나씩.

1. 데이터 품질: 라벨 오류, 형식 불일치, 서빙 입력과의 차이
2. 서빙 입력에 맞추기: serve 점수가 valid보다 크게 낮으면 RAFT식 학습 입력(관련+방해 발췌 혼합, 근거 인용 답) (p.161-162)
3. 데이터 양·분포: 약한 `category` 보강, 길이·출처·형식 다양화, 한 질문에 여러 추론 경로 (p.164, 231)
4. 프롬프트 형식·출력 스키마
5. 망각이 보이면(`regress` 하락): 도메인 밖 일반 데이터를 소량 섞기 (p.151)
6. 하이퍼파라미터: 아래 기준
7. SFT로 더 안 오를 때만: Rejection Sampling+SFT(여러 답 생성 → 채점기 통과분만 재학습, train에서만) → DPO(전문가가 고친 답=chosen, 모델 오답=rejected). RL(GRPO 등)은 검증기가 있고 모델이 가끔 맞힐 때만 고려. 지금 학습기는 SFT만 지원 (p.207, 223, 228, 240)

## 하이퍼파라미터 기준 (교재 11장 + 파일럿)

- LoRA는 attention+MLP 전체 층. 빼지 않는다 (p.177-178).
- lr: 풀 FT의 약 10배, 기본 2e-4. LoRA 최적 lr은 랭크와 거의 무관하므로 **r만 바꾸는 run에서 lr은 그대로** (p.176).
- r: 16에서 시작. 학습 loss가 일찍 평평해지고 valid도 안 오르면(용량 부족) 32→64로 올린다. 대략 LoRA 파라미터 수가 학습 토큰 수보다 훨씬 작으면 용량 부족을 의심 (p.175, 178).
- epochs: 2(파일럿). eval_loss 최저 step 이후 오르면 과적합 → epochs ↓ 또는 데이터 ↑.
- warmup 5% + cosine (p.145). T4 fp16에서 발산하면 lr ↓, warmup ↑.

## 선택 평가 split

- `regress`: 도메인 밖 일반 질의 30~50개(답 형식 유지, 한국어 일반 지식 등). 학습 후 일반 능력이 무너졌는지 본다(망각, p.151). 정답이 짧게 정해진 질의로 만들어 정규화 일치로 채점하거나 Judge를 쓴다(과제 채점기와 별도 `eval/regress_scorer.py`). base.yaml `data.regress`에 경로를 넣고 노트북 `PREDICT_SPLITS`에 추가. 베이스라인 점수도 함께 잰다.

## 시간 계산 (T4 무료)

- 스모크에서 잰 sec/step × 총 step = 학습 시간. 10시간을 넘으면 run을 세션 여러 번에 나눠 재개한다.
- 예: 파일럿 Gemma 4 E4B, max_seq 2048, 유효 배치 8 → 5.1 sec/iter [실측, 파일럿 2026-12-16].
