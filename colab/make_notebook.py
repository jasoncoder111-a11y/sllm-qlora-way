"""Colab 노트북 생성기. 노트북을 손으로 고치지 말고 이 파일을 고친 뒤 다시 만든다.

  python colab/make_notebook.py   ->  colab/train.ipynb
"""
import json
from pathlib import Path

CELLS = [
    ("md", """# sqw: QLoRA 학습 (Colab)
1번 셀의 값만 바꾸고 위에서부터 차례로 실행합니다. 세션이 끊기면 **런타임 다시 연결 → 1·2·3·5번 → 7번**을 다시 실행하면 마지막 체크포인트에서 이어갑니다.
결과는 모두 Drive `sqw/<PROJECT>/runs/<RUN_ID>/`에 남습니다. 끝나면 9번 셀 출력을 Claude에게 붙여 넣거나, Drive 동기화 폴더를 Claude가 읽게 하세요."""),
    ("code", """# 1. 설정
PROJECT = "sllm-qlora-way"          # projects/ 아래 폴더 이름
RUN_ID = "b0-exaone3.5-7.8b"          # projects/<PROJECT>/runs/<RUN_ID>.yaml  (b0-로 시작하면 학습 없이 추론만)
GIT_REF = "main"               # 재현하려면 커밋 SHA로 고정
SMOKE_STEPS = 0                # 0이면 본 학습. 처음 한 번은 8로 시험
TIME_BUDGET_MIN = 600          # 이 시간이 지나면 저장 후 멈춤 (무료 세션 최대 12시간)
PREDICT_SPLITS = ["valid"]     # test는 최종 1회만: 사람 확인 후 ["test"]로
DRIVE_BASE = "/content/drive/MyDrive/sqw"
REPO = "https://github.com/jasoncoder111-a11y/sllm-qlora-way"
"""),
    ("code", """# 2. Drive 연결
from google.colab import drive
drive.mount("/content/drive")
import os
PROJ_DIR = f"{DRIVE_BASE}/{PROJECT}"
RUN_DIR = f"{PROJ_DIR}/runs/{RUN_ID}"
assert os.path.isdir(f"{PROJ_DIR}/data"), f"Drive에 {PROJ_DIR}/data 가 없습니다"
os.makedirs(RUN_DIR, exist_ok=True)
print(RUN_DIR)
"""),
    ("code", """# 3. 코드 받기 + 패키지 설치 (HF 로그인보다 먼저: 파일럿 이슈 I3)
!rm -rf /content/sqw && git clone -q {REPO} /content/sqw && cd /content/sqw && git checkout -q {GIT_REF} && git log -1 --oneline
!pip install -q -r /content/sqw/requirements-colab.txt
!pip install -q -e /content/sqw --no-deps
"""),
    ("code", """# 4. GPU 확인
!nvidia-smi --query-gpu=name,memory.total --format=csv
"""),
    ("code", """# 5. HF 로그인 (선택: 비공개/동의 필요 모델일 때. Colab 보안 비밀 HF_TOKEN)
try:
    from google.colab import userdata
    from huggingface_hub import login
    login(userdata.get("HF_TOKEN"))
except Exception as e:
    print("HF 로그인 건너뜀:", type(e).__name__)
"""),
    ("code", """# 6. 현재 상태 (이어하기 전 확인)
import json, pathlib
st = pathlib.Path(RUN_DIR, "status.json")
print(st.read_text() if st.exists() else "새 run")
print(sorted(p.name for p in pathlib.Path(RUN_DIR, "checkpoints").glob("checkpoint-*")) if pathlib.Path(RUN_DIR, "checkpoints").exists() else "체크포인트 없음")
"""),
    ("code", """# 7. 학습 (끊기면 이 셀만 다시 실행하면 이어감)
CFG = f"/content/sqw/projects/{PROJECT}/runs/{RUN_ID}.yaml"
extra = f"--max_steps {SMOKE_STEPS}" if SMOKE_STEPS else ""
if RUN_ID.startswith("b0-"):
    print("베이스라인 run: 학습 건너뜀")
else:
    !cd /content/sqw && python -m sqw.train --config {CFG} --run_dir {RUN_DIR} --project_root {PROJ_DIR} --time_budget_min {TIME_BUDGET_MIN} {extra}
"""),
    ("code", """# 8. 추론 (채점은 로컬에서 Claude가 sqw.score로)
import os
CFG = f"/content/sqw/projects/{PROJECT}/runs/{RUN_ID}.yaml"
adapter = f"{RUN_DIR}/adapter"
for sp in PREDICT_SPLITS:
    a = f"--adapter {adapter}" if os.path.isdir(adapter) else ""
    !cd /content/sqw && python -m sqw.predict --config {CFG} --split {sp} --project_root {PROJ_DIR} {a} --out {RUN_DIR}/predictions/{sp}.jsonl
"""),
    ("code", """# 9. 요약 (이 출력을 Claude에게 전달)
!cat {RUN_DIR}/status.json; echo; tail -n 8 {RUN_DIR}/logs/train_log.jsonl 2>/dev/null; wc -l {RUN_DIR}/predictions/*.jsonl; ls -la {RUN_DIR} {RUN_DIR}/predictions 2>/dev/null
"""),
]


def build() -> dict:
    cells = []
    for kind, src in CELLS:
        c = {"cell_type": "markdown" if kind == "md" else "code", "metadata": {},
             "source": src.strip("\n").splitlines(keepends=True)}
        if kind == "code":
            c.update(execution_count=None, outputs=[])
        cells.append(c)
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"accelerator": "GPU", "colab": {"provenance": []},
                         "kernelspec": {"name": "python3", "display_name": "Python 3"}}}


if __name__ == "__main__":
    out = Path(__file__).with_name("train.ipynb")
    out.write_text(json.dumps(build(), ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out)
