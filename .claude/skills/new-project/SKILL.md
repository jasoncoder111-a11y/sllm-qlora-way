---
name: new-project
description: 새 도메인 업무로 QLoRA 프로젝트를 시작할 때 projects/_template을 복사하고 G0 업무 정의를 사용자와 채운다.
argument-hint: "<project-name> [업무 한 줄 설명]"
disable-model-invocation: true
---

새 프로젝트 `$ARGUMENTS`를 시작한다.

1. 이름은 영문 소문자-하이픈. `projects/<name>/`이 이미 있으면 멈추고 알린다.
2. `cp -r projects/_template projects/<name>` 후 `config/base.yaml`의 `project:`를 바꾼다.
3. G0를 채우기 위해 사용자에게 **한 번에** 묻는다(이미 답한 것은 빼고):
   - 이 모델이 하는 업무를 한 문장으로 (누가, 무엇을 받아, 무엇을 내놓나)
   - 실제 입력 예시 1개와 원하는 출력 예시 1개
   - 성공 기준 (어떤 숫자가 얼마면 쓸 만한가)
   - 실제 사용 때 입력은 어떻게 만들어지나 (사람이 붙여넣기 / 검색 발췌 / 시스템 연동)
   - 원천 자료와 양, 정답(라벨)을 누가 판단할 수 있나
   - 프롬프트만으로 해 봤나, 결과는
4. 답을 PROJECT.md G0 절에 정리하고 "상태"를 `G0 완료 대기(사용자 확인)`로.
5. 출력 형식이 JSON이면 키와 허용값을 확정해 PROJECT.md에 적는다. 채점기가 이걸 읽는다.
6. Drive에 만들 폴더를 알려준다: `내 드라이브/sqw/<name>/data/`.
7. 다음 단계로 `/freeze-eval`을 안내한다.
