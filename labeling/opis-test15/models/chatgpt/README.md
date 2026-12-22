# ChatGPT 사건분석 보고서 — 독립 감사 완료, 전문가 승인 전 초안

ROOT-001~ROOT-038의 1~6절 보고서와 추적 보고서 각 38건을 작성하고 Gemini의 S5b 독립 블라인드 감사 38건·1,374속성을 반영했다. 모든 문서는 전문가 승인 전이며 `approved=false`, `can_ship=false`이다.

감사 원본은 각 사건의 `s5b_audit.json`에 보존했다. 1,368개는 원래 판정 유지, 6개는 감사 권고를 수용하여 `weak`에서 `insufficient`로 조정했다. 이는 ChatGPT 작성자의 사후 검토이며 독립 중재·전문가 판정이 아니다. 여섯 변경의 원래 사유, 새 사유, 근거 문단과 원본 감사·수정본 해시는 각 `s5b_resolution.json`에 기록했다. ChatGPT 감사의 미해결 이견은 0개지만, 전체 3모델 통합표의 전문가 검토는 별도로 남아 있다.

## 감사 이견 6개 검토 결과

| 사건·속성 | 조정 | 검토 요지 | 변경 이력 |
|---|---|---|---|
| ROOT-002 QA4 | weak → insufficient | 우회유량 정상 지시·절차 공백을 QA4의 별도 이탈로 확정하기에는 인용 범위가 부족함 | [기록](cases/ROOT-002/s5b_resolution.json) |
| ROOT-004 CO1 | weak → insufficient | 연락 미응답·인지 지연과 즉시 보고 시도를 함께 고려하면 CO1의 별도 이탈은 불충분함 | [기록](cases/ROOT-004/s5b_resolution.json) |
| ROOT-010 QA3 | weak → insufficient | 계기 오표시·상황 오인을 의문·반대의견 미제시와 구분함 | [기록](cases/ROOT-010/s5b_resolution.json) |
| ROOT-022 LA1 | weak → insufficient | 업무 중복·감독 미흡을 인력·설비·예산 제공 실패로 확대하지 않음 | [기록](cases/ROOT-022/s5b_resolution.json) |
| ROOT-030 QA3 | weak → insufficient | 보호논리 오해와 부정확성 인식 후 이견 미제시를 구분함 | [기록](cases/ROOT-030/s5b_resolution.json) |
| ROOT-038 QA3 | weak → insufficient | 배수 완료 판단 오류와 의문·반대의견 미제시를 구분함 | [기록](cases/ROOT-038/s5b_resolution.json) |

## 현재 상태와 보관 자료

[진행 현황](../../index/progress.json)과 [통합표](../../gold/consensus/three_ai_matrix.json)는 현재 상태를 나타낸다. [감사 전달 패키지](audit_handoff/README.md)와 [ZIP](chatgpt_s5b_audit_package.zip)은 **감사 전 입력의 보관본**이며, 그 안의 감사 대기 표시는 생성 당시 상태다. 독립성을 추적할 수 있도록 입력과 원래 감사 결과를 새 판정으로 덮어쓰지 않았다.

1~3절은 검증된 사실·원인·40속성 판정, 4~5절은 교육용 창작, 6절은 기술 참고사항이다. 3모델 합의·학습용 데이터 생성은 전문가 승인·배포 승인과 구분한다.

## 사건별 보고서

| 사건 | 사건명 | 1~6절 보고서 | 추적 보고서 |
|---|---|---|---|
| ROOT-001 | 월성2호기 액체폐기물계통 밸브 오배열에 의한 비계획적인 방사성물질 방출 | [보고서](cases/ROOT-001/report.md) | [추적 보고서](cases/ROOT-001/report.trace.md) |
| ROOT-002 | 한빛6호기 기체방사성물질 배출운전 중 격납건물 배기감시기를 통한 연속감시 미수행 | [보고서](cases/ROOT-002/report.md) | [추적 보고서](cases/ROOT-002/report.trace.md) |
| ROOT-003 | 월성4호기 계획예방정비 중 등급3전원 모선 저전압에 의한 자동순차접속신호 미발생 | [보고서](cases/ROOT-003/report.md) | [추적 보고서](cases/ROOT-003/report.trace.md) |
| ROOT-004 | 월성3호기 13.8kV 등급4전원 BUB 모선 화재 및 전원상실에 의한 원자로 정지 | [보고서](cases/ROOT-004/report.md) | [추적 보고서](cases/ROOT-004/report.trace.md) |
| ROOT-005 | 신한울2호기 보조건물 관리구역 정상배기 공기정화기 입구 방사선감시기 경보 발생 | [보고서](cases/ROOT-005/report.md) | [추적 보고서](cases/ROOT-005/report.trace.md) |
| ROOT-006 | 월성2호기 계획예방정비 중 등급4전원 모선 인입차단기 개방에 의한 예비디젤발전기 #2 자동기동 | [보고서](cases/ROOT-006/report.md) | [추적 보고서](cases/ROOT-006/report.trace.md) |
| ROOT-007 | 고리3호기 발전기 여자변압기 고압측 케이블 접속부 손상에 의한 터빈·발전기 및 원자로 자동정지 | [보고서](cases/ROOT-007/report.md) | [추적 보고서](cases/ROOT-007/report.trace.md) |
| ROOT-008 | 신월성2호기 제어봉구동전원계통 출력차단기 개방에 따른 원자로 자동정지 | [보고서](cases/ROOT-008/report.md) | [추적 보고서](cases/ROOT-008/report.trace.md) |
| ROOT-009 | 고리3호기 증기발생기 C 수위 저저에 의한 원자로 자동정지 | [보고서](cases/ROOT-009/report.md) | [추적 보고서](cases/ROOT-009/report.trace.md) |
| ROOT-010 | 한울 6호기 원자로냉각재펌프 2대 정지로 인한 원자로 자동정지 | [보고서](cases/ROOT-010/report.md) | [추적 보고서](cases/ROOT-010/report.trace.md) |
| ROOT-011 | 한빛 1호기 원자로특성시험 중 부주의한 제어봉 인출에 따른 보조급수계통 작동 및 원자로 수동정지 | [보고서](cases/ROOT-011/report.md) | [추적 보고서](cases/ROOT-011/report.trace.md) |
| ROOT-012 | 월성 3호기 써지보호기 손상에 따른 원자로냉각재펌프 1번 정지 및 원자로 자동정지 | [보고서](cases/ROOT-012/report.md) | [추적 보고서](cases/ROOT-012/report.trace.md) |
| ROOT-013 | 월성 3호기 계획예방정비 중 가압기 배수밸브 오조작에 의한 냉각재 누설 | [보고서](cases/ROOT-013/report.md) | [추적 보고서](cases/ROOT-013/report.trace.md) |
| ROOT-014 | 고리 4호기 증기발생기 A 수실 배수밸브 용접부 누설부위 정비를 위한 원자로 수동정지 | [보고서](cases/ROOT-014/report.md) | [추적 보고서](cases/ROOT-014/report.trace.md) |
| ROOT-015 | 한울 5호기 원자로 HJTC 배기구 누설 정비를 위한 원자로 수동정지 | [보고서](cases/ROOT-015/report.md) | [추적 보고서](cases/ROOT-015/report.trace.md) |
| ROOT-016 | 한빛 1호기 복수기 진공상실에 의한 터빈발전기 및 원자로 자동정지 | [보고서](cases/ROOT-016/report.md) | [추적 보고서](cases/ROOT-016/report.trace.md) |
| ROOT-017 | 고리 4호기 써지보호기 손상에 따른 원자로냉각재펌프 B 정지로 인한 원자로 자동정지 | [보고서](cases/ROOT-017/report.md) | [추적 보고서](cases/ROOT-017/report.trace.md) |
| ROOT-018 | 한빛 3호기 증기발생기 세관누설 정비를 위한 출력감발 중 원자로 자동정지 | [보고서](cases/ROOT-018/report.md) | [추적 보고서](cases/ROOT-018/report.trace.md) |
| ROOT-019 | 한빛 2호기 교체 고압차단기반 개체시험의 작업관리 미흡에 따른 한빛 1·2호기 안전모선 저전압 및 비상디젤발전기 기동 | [보고서](cases/ROOT-019/report.md) | [추적 보고서](cases/ROOT-019/report.trace.md) |
| ROOT-020 | 월성 4호기 계획예방정비 중 가압기 증기배출밸브 배관연결부 관통결함 발견 | [보고서](cases/ROOT-020/report.md) | [추적 보고서](cases/ROOT-020/report.trace.md) |
| ROOT-021 | 한빛 2호기 M-G set 출력차단기의 부적절한 개방에 의한 원자로정지 및 안전주입 | [보고서](cases/ROOT-021/report.md) | [추적 보고서](cases/ROOT-021/report.trace.md) |
| ROOT-022 | 고리 4호기 증기발생기 이물질 신호 점검을 위한 수동정지 및 냉각 중 부적절한 안전주입 | [보고서](cases/ROOT-022/report.md) | [추적 보고서](cases/ROOT-022/report.trace.md) |
| ROOT-023 | 울진 1호기 출력 고증가율 신호 발생에 의한 원자로 자동정지 | [보고서](cases/ROOT-023/report.md) | [추적 보고서](cases/ROOT-023/report.trace.md) |
| ROOT-024 | 울진 2호기 가압기 살수밸브 고장개방에 따른 원자로 미임계 진입 및 부적절한 안전주입 우회 | [보고서](cases/ROOT-024/report.md) | [추적 보고서](cases/ROOT-024/report.trace.md) |
| ROOT-025 | 울진 6호기 계획예방정비 중 부적절한 안전주입 | [보고서](cases/ROOT-025/report.md) | [추적 보고서](cases/ROOT-025/report.trace.md) |
| ROOT-026 | 고리 2호기 원자로냉각재펌프 정지로 인한 원자로 자동정지 | [보고서](cases/ROOT-026/report.md) | [추적 보고서](cases/ROOT-026/report.trace.md) |
| ROOT-027 | 고리 3호기 계획예방정비 중 지락으로 인한 고리 3·4호기 안전모선 저전압 및 비상디젤발전기 기동 | [보고서](cases/ROOT-027/report.md) | [추적 보고서](cases/ROOT-027/report.trace.md) |
| ROOT-028 | 신고리 1호기 시운전 중 살수격리밸브 비정상 개방에 의한 원자로냉각재의 원자로건물 살수 | [보고서](cases/ROOT-028/report.md) | [추적 보고서](cases/ROOT-028/report.trace.md) |
| ROOT-029 | 월성 2호기 계획예방정비 중 역전력계전기 오작동에 의한 소외전원상실 및 예비디젤발전기2번 기동 | [보고서](cases/ROOT-029/report.md) | [추적 보고서](cases/ROOT-029/report.trace.md) |
| ROOT-030 | 울진 1호기 원자로냉각재계통 가열 중 부적절한 안전주입신호 발생 | [보고서](cases/ROOT-030/report.md) | [추적 보고서](cases/ROOT-030/report.trace.md) |
| ROOT-031 | 월성 1호기 비상발전기실 스프링클러 오작동에 의한 원자로건물 격리신호 발생 | [보고서](cases/ROOT-031/report.md) | [추적 보고서](cases/ROOT-031/report.trace.md) |
| ROOT-032 | 영광 5호기 탈염수 공급모관 방사능 검출 원인조사를 위한 원자로 수동정지 | [보고서](cases/ROOT-032/report.md) | [추적 보고서](cases/ROOT-032/report.trace.md) |
| ROOT-033 | 울진 4호기 증기발생기 세관 손상 | [보고서](cases/ROOT-033/report.md) | [추적 보고서](cases/ROOT-033/report.trace.md) |
| ROOT-034 | 고리 1호기 증기발생기 저저수위 시험신호에 의한 원자로정지 | [보고서](cases/ROOT-034/report.md) | [추적 보고서](cases/ROOT-034/report.trace.md) |
| ROOT-035 | 증기덤프밸브 동작불량에 의한 증기발생기 수위제어 실패로 원자로정지 | [보고서](cases/ROOT-035/report.md) | [추적 보고서](cases/ROOT-035/report.trace.md) |
| ROOT-036 | 비상정지 논리시험 중 Block Relay 접점불량에 의한 정지차단기 개방으로 원자로정지 | [보고서](cases/ROOT-036/report.md) | [추적 보고서](cases/ROOT-036/report.trace.md) |
| ROOT-037 | 냉각재계통 과압보호밸브 구동장치 고장에 따른 원자로정지 및 탈기응축기 중수누설 | [보고서](cases/ROOT-037/report.md) | [추적 보고서](cases/ROOT-037/report.trace.md) |
| ROOT-038 | 월성2호기 감속재정화계통 필터 상부 덮개를 통한 중수 누설 | [보고서](cases/ROOT-038/report.md) | [추적 보고서](cases/ROOT-038/report.trace.md) |
