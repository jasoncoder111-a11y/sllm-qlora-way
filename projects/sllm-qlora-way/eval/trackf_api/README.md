# OPIS 트랙 F: 페이블 검수단

원전 사건보고서의 안전문화 판정을 Claude Fable 검수자 3명이 따로 판정하고, 의견이 갈리면 조정자가 정합니다. 개인 연구에서 사람 검수를 대신하는 "트랙 F"이며, 나중에 사람이 하는 "트랙 H"와 비교합니다.

## 준비 (Windows, 처음 한 번)
1. https://www.python.org/downloads/ 에서 Python 3.10 이상을 설치합니다. 설치 화면에서 "Add python.exe to PATH"를 켭니다.
2. zip을 풉니다(파일을 우클릭하고 "압축 풀기"). 예: `C:\opis-trackF`
3. PowerShell을 열고 실행합니다.

```powershell
cd C:\opis-trackF
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe review.py check
```

"정상: 검토큐 807행 ..."이 나오면 준비가 끝난 것입니다. 여기까지는 비용이 들지 않습니다.

## API 로그인
https://platform.claude.com 의 Console 계정과 사용 크레딧이 필요합니다. Console에서 API 키를 만들고, 실행할 PowerShell 창에서 입력합니다. 키는 창을 닫으면 사라집니다. 파일이나 메일에 적지 마세요.

```powershell
$env:ANTHROPIC_API_KEY = "여기에 키"
```

Anthropic의 `ant` CLI를 설치해 쓰고 있다면 키 대신 `ant auth login`으로 로그인해도 됩니다.

## 실행

```powershell
# 1) 사건 1건만 시험
.\.venv\Scripts\python.exe review.py run --set test --limit 1

# 2) 신규 15건의 필수 90행
.\.venv\Scripts\python.exe review.py run --set test

# 3) 요약의 extra_158에 "추가 검수 필요"가 나올 때만
.\.venv\Scripts\python.exe review.py run --set extra

# 4) 기존 38건의 필수 124행
.\.venv\Scripts\python.exe review.py run --set train
```

- 1번 결과의 비용(`usd_estimate`)을 보고 전체 비용을 가늠한 뒤 2번으로 넘어가세요.
- 한 번 실행에 약 $30를 쓰면 새 요청을 멈춥니다. 바꾸려면 `--max-usd 50`을 붙입니다. 이미 보낸 요청 때문에 조금 넘을 수 있습니다. 정확한 청구액은 Console에서 확인하세요.
- 중간에 멈추면 같은 명령을 다시 실행합니다. 끝난 부분은 건너뜁니다.
- 처음부터 다시 하려면 `out` 폴더 이름을 바꾸고 실행합니다.

## 기존 38건만 이어서 할 때 (2026-12-19 새 패키지)
신규 15건(test·extra)은 끝났으므로 4번 `--set train`만 실행합니다.

- 새 zip은 이전 폴더에 덮어쓰지 말고 `C:\`에 풉니다. `C:\opis-trackF2` 폴더가 생기며, 아래 명령의 `C:\opis-trackF`는 이 이름으로 바꿔 씁니다. 이전 `out` 폴더는 트랙 비교에 필요하니 그대로 둡니다.
- 새 폴더에서 "준비" 3번과 "API 로그인"을 다시 합니다. 키는 PowerShell 창마다 다시 입력합니다.
- 먼저 `--set train --limit 1`로 사건 1건만 돌려 비용을 확인합니다. 이어서 `--limit` 없이 실행하면 끝난 사건은 건너뜁니다.
- 바뀐 점: 줄바꿈 자리에서 끊기던 인용을 문장 단위로 넓힙니다. 검수자가 처음 고른 인용은 `out/raw/`에 그대로 남습니다.

## 결과 (`out` 폴더)
| 파일 | 내용 |
|---|---|
| `OPIS_trackF_review.xlsx` | 검수 엑셀에 판정·사유·근거를 채운 것. 오른쪽에 A·B·C 개별 판정과 일치 여부 |
| `trackF_labels.jsonl` | 모델 평가에 쓸 정답 파일 |
| `summary.json` | 판정 분포, 일치율, kappa, 비용, 미확정 행 |
| `raw/` | 검수자별 원본 응답. 트랙 비교에 필요하니 지우지 마세요 |

## 결과를 GitHub로 보내기
검수는 `C:\opis-trackF`에서 하고, 결과만 프로젝트 저장소의 `trackf-results` 브랜치에 올립니다. Git for Windows(https://git-scm.com/download/win)가 필요하고, 저장소에 쓰기 권한이 있는 `jasoncoder111-a11y` 계정으로 로그인해야 합니다. 첫 push 때 브라우저 로그인 창이 뜹니다.

```powershell
# 처음 한 번
git clone https://github.com/jasoncoder111-a11y/sllm-qlora-way.git C:\sllm-qlora-way
cd C:\sllm-qlora-way
git switch -c trackf-results

# 검수가 끝날 때마다
cd C:\sllm-qlora-way
$dst = "projects\sllm-qlora-way\labels\trackF"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item C:\opis-trackF\out\* $dst -Recurse -Force
git add $dst
git commit -m "트랙 F 검수 결과"
git push -u origin trackf-results
```

원래 컴퓨터에서는 `git fetch` 뒤 `origin/trackf-results`에서 결과를 가져와 확인하고 합칩니다.

- 이 저장소는 공개입니다. 올리면 신규 15건의 정답도 공개되므로, 사람 검수자가 보지 않게 하고 싶다면 트랙 H가 끝난 뒤 올리거나 `out` 폴더를 압축해 직접 옮기세요.
- API 키는 어떤 파일에도 넣지 마세요. 이 도구는 키를 저장하지 않습니다.
- 기존 38건의 공개 자료와 기준 문서: https://github.com/worldinyj/opis-gold-benchmarks

## 패키지 자료 (`data` 폴더)
- `review.xlsx`: 검수 엑셀 양식(5시트). 사람 검수(트랙 H)도 이 빈 파일로 합니다.
- `preprocessed/`: 보고서 53건의 문단별 원문. 검수단은 이것을 읽습니다.
- `pdf/`: 신규 15건(ROOT-101~115) PDF
- `pdf_links_38.csv`: 기존 38건 PDF의 Google Drive 링크(합계 55MB라 메일에 넣지 못함)
- `manifest.json`: 표본 40건과 미표본 158건 목록

## 알아둘 점
- 검토자는 `AI-검수단(모델명)`으로 기록합니다. 사람 검수와 섞지 마세요.
- 사람 검수자에게는 사람 검수가 끝날 때까지 이 결과를 보여 주지 마세요.
- 신규 15건은 평가용입니다. 학습 데이터에 넣지 마세요.
- 검수자에게는 기존 세 AI의 판정을 보내지 않습니다.
- 페이블이 안전 필터로 답을 거절하면 다른 Claude 모델이 대신 답하게 되어 있습니다. 그런 행은 검토자 칸에 그 모델명이 함께 적힙니다.
- 보고서 내용은 Anthropic API로 전송됩니다. 페이블은 30일 데이터 보관이 필요해, 보관 안 함(ZDR) 조직에서는 쓸 수 없습니다.
- 검수자 셋은 같은 모델이라 같은 실수를 함께 할 수 있습니다. 일치율은 정확도가 아닙니다.

## 문제가 생기면
- `AuthenticationError`: 키를 다시 입력합니다.
- `credit balance is too low`: Console에서 크레딧을 채웁니다.
- `RateLimitError`: `--workers 1`을 붙여 다시 실행합니다.
- 엑셀 저장 실패: 결과 엑셀을 닫고 `review.py export`를 실행합니다.
