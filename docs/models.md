# 대상 경량 모델 3종

프리셋: `configs/models/<key>.yaml`. run 설정에서 `extends: [../config/base.yaml, ../../../configs/models/<key>.yaml]`로 고른다.
로드 규칙(계열별 처리)은 `src/sqw/models.py`.

| 항목 | Gemma 4 E4B | Qwen3-8B | EXAONE-3.5-7.8B |
|---|---|---|---|
| key | `gemma4-e4b` | `qwen3-8b` | `exaone3.5-7.8b` |
| 개발사 | Google | Alibaba (Qwen) | LG AI연구원 |
| 파라미터 | 실효 약 4B (층별 임베딩 포함 약 8B) | 약 8.2B | 약 7.8B |
| 층 / 은닉 차원 | 42 / 2,560 | 36 / 4,096 | 32 / 4,096 |
| 어휘 수 | 262,144 | 151,936 | 102,400 |
| 컨텍스트 | 128K | 32K (확장 128K) | 32K |
| 입력 | 텍스트·이미지·오디오 | 텍스트 | 텍스트 |
| 언어 | 다국어 | 다국어, thinking 모드(끔) | 한국어·영어 |
| 라이선스 | Apache-2.0 | Apache-2.0 | **1.1-NC (연구 목적만)** |
| 가중치 | QAT 원본(bf16 15.9GB) → 로드 때 4bit | unsloth 사전 4bit (7.5GB) | 원본(fp32 31GB) → 로드 때 4bit (약 4.9GB) |
| HF id | `google/gemma-4-E4B-it-qat-q4_0-unquantized` | `unsloth/Qwen3-8B-unsloth-bnb-4bit` | `LGAI-EXAONE/EXAONE-3.5-7.8B-Instruct` |

## 계열별 주의 (파일럿에서 확인)

| 모델 | 처리 | 이유 |
|---|---|---|
| Gemma 4 E4B | 멀티모달 클래스로 로드 후 비전·오디오 타워 제거, T4에서 층별 임베딩표(5.25GiB)를 CPU에 둠, LoRA는 언어 모델 층만 | 메모리. `prepare_model_for_kbit_training`은 OOM(I4) |
| Gemma 4 E4B | HF 로그인 필요할 수 있음(이용 동의) | 노트북 5번 셀, Colab 보안 비밀 `HF_TOKEN` |
| Gemma 4 E4B | 리비전 `476025a0` 고정, 허브의 사전 컴파일 커널 끔(`use_kernels=False`) | 파일럿과 같은 조건. 커널을 끼운 상태는 시험하지 않음 |
| Qwen3-8B | 채팅 템플릿 `enable_thinking=False`를 학습·추론에 똑같이 | 템플릿이 빈 `<think></think>`를 붙임. 둘이 다르면 입력 분포가 달라짐 |
| Qwen3-8B | 사전 4bit라 양자화 설정을 따로 넣지 않음(`prequantized: true`) | |
| EXAONE 3.5 | 리비전 `553ea250` 고정, 원격 코드 대신 transformers의 Llama 코드로 로드(가중치 이름만 바꿈). LoRA 대상도 Llama 이름(`o_proj`, `gate_proj` 등) | 원격 코드는 transformers 5.25.1에서 오류가 나고, 고쳐도 `generate`의 캐시가 어긋나 오류 없이 틀린 글을 만든다. Llama 코드는 계산값이 같다(2026-12-19 확인). 파일럿 어댑터(`out_proj`, `c_fc_0` 이름)는 바로 붙지 않는다 |
| 공통 (T4) | bf16은 하드웨어가 지원할 때만. 사전 4bit 모델의 계산 형식도 맞춤. 어텐션의 `enable_gqa` 옵션을 끔(`_avoid_math_attention`) | 둘 중 하나라도 어긋나면 PyTorch가 메모리 절약형 어텐션을 거절하고 길이 제곱의 메모리를 쓰는 math 방식으로 넘어가 6천 토큰대 입력에서 OOM |
| EXAONE 3.5 | 연구 목적에만 사용. 판매하지 않는 업무 적용도 안 됨 | 라이선스 2.1a "solely for research purposes", 4.2 출력물도 연구 목적만. 업무에 쓰려면 LG 서면 허락 또는 Qwen3-8B로 교체 (2026-12-18 원문 확인) |

## 고르는 순서 (G3)

1. 세 모델 모두 `b0-<key>` 베이스라인 추론(학습 없음)으로 같은 valid셋 점수를 낸다.
2. 라이선스(배포 용도), 점수, T4 시간으로 1~2개로 좁힌다. 셋 다 학습하지 않는다.
3. 좁힌 모델로 `r000-smoke` → 본 학습.

## 파일럿 참고값 (opis 안전문화 T-A 과제, Colab T4)

- Gemma 4 E4B: max_seq 2048, 유효 배치 8, 5.1 sec/step, peak 9.3GB. QAT 베이스 fold_0 AUC 0.861.
- Qwen3-8B: max_seq 4096, 2에폭.
- EXAONE 3.5 7.8B: max_seq 4096, 2에폭 92스텝, test AUC 0.976 / F1 0.838 (2026-12-18).
과제가 바뀌면 다시 잰다. 이 값은 시간 어림에만 쓴다.
