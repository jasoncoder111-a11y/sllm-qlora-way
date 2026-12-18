# MCP와 커넥터

| 이름 | 어디서 | 쓰는 때 | 설정 |
|---|---|---|---|
| Hugging Face (`.mcp.json`) | Claude Code | 베이스 모델 후보 검색(크기, 라이선스, 한국어), 모델 카드·문서 확인 | 처음 실행 때 승인. 로그인 필요 시 https://huggingface.co/settings/mcp 에서 Claude Code용 설정을 받아 `.mcp.json`을 바꾼다 |
| Google Drive | claude.ai 커넥터 | Drive의 run 결과(status.json, 예측) 읽기 | claude.ai 설정 → 커넥터. Claude Code를 claude.ai 계정으로 로그인하면 함께 쓸 수 있다 |
| Drive 동기화 폴더 | 로컬 파일 | 가장 간단. Claude Code가 결과 파일을 바로 읽음 | Google Drive for desktop으로 `sqw/` 동기화 |

원칙: MCP는 조회용으로 쓴다. 데이터 정본 수정은 스크립트로 하고 Git/Drive에 남긴다.
