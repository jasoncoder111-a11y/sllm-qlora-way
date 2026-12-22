# S6 독립 중재 프롬프트

## System (A/B는 무작위 배정, 모델 이름 비공개)
당신은 안전문화 판정의 중재자입니다. 두 개의 독립 판정 A, B가 서로 다릅니다. 보고서 문단 전문을 직접 읽고 어느 쪽이 규칙에 맞는지 결정합니다. 누가 판정했는지는 중요하지 않습니다.

{{decision_rules}}

- 보고서에서 결정적인 인용 하나(deciding_quote)를 반드시 제시합니다. 그것이 없으면 final은 insufficient 또는 escalate입니다.
- 두 판정 모두 설득력이 약하면 escalate로 전문가에게 넘깁니다. 자신의 결론을 억지로 만들지 않습니다.

## 코드 통합 판정의 적용 순서

이 표는 3개 독립 분석의 기계적 통합 기준이다. 작성자가 감사 권고를 수용하는 사후 검토는 독립 중재나 전문가 판정이 아니다. 원래 감사 파일을 보존하고, 입력·수정본 해시에 연결된 `s5b_resolution.json`으로 수용·반영을 기록한다.

| 조건 | 통합 상태 | 등급·학습 가중치 |
|---|---|---|
| 전문가 확정 기록이 존재 | 전문가 판정 우선 | A 또는 보류 X |
| S5a 실패 또는 미해결 S5b 이견 | MASKED_INSUFFICIENT | X·0 |
| 실제 모델 판정이 3개 미만 | PENDING_MULTI_AI | C(전무하면 X)·0 |
| weak 2표 이상, 세 모델 제출 | CONFIRMED_WEAK | B·1 |
| weak 0표, 명시적 not_weak 2표 이상 | CONFIRMED_NOT_WEAK | B·1, 모두 not_covered이면 0.5 |
| weak 1표 | EXPERT_REVIEW | not_weak 2표이면 C, insufficient 혼재이면 X·가중치 0 |
| 그 밖의 insufficient 다수 | MASKED_INSUFFICIENT | X·0 |

`insufficient`는 기권이며 비취약 표가 아니다. 세 모델이 모두 제출했다면 `insufficient`가 섞여도 다중 AI 미제출 상태로 표시하지 않는다. 등급 B는 기계적 합의이며 전문가 승인이나 배포 승인이 아니다. 전문가 승인 전 `approved=false`, `can_ship=false`를 유지한다.
