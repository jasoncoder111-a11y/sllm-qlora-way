"""Colab·Kaggle 노트북 생성기. 노트북을 손으로 고치지 말고 이 파일을 고친 뒤 다시 만든다.

  python colab/make_notebook.py   ->  colab/train.ipynb, colab/kaggle_baseline.ipynb, colab/kaggle_train.ipynb
"""
import json
from pathlib import Path

CELLS = [
    ("md", """# sqw: QLoRA 학습 (Colab)
1번 셀의 값만 바꾸고 위에서부터 차례로 실행합니다. 세션이 끊기면 **런타임 다시 연결 → 1·2·3·5번 → 7번**을 다시 실행하면 마지막 체크포인트에서 이어갑니다.
결과는 모두 Drive `sqw/<PROJECT>/runs/<RUN_ID>/`에 남습니다. 끝나면 9번 셀 출력을 Claude에게 붙여 넣거나, Drive 동기화 폴더를 Claude가 읽게 하세요."""),
    ("code", """# 1. 설정
PROJECT = "sllm-qlora-way"          # projects/ 아래 폴더 이름
RUN_ID = "r003-gemma4-e4b-oversample"  # projects/<PROJECT>/runs/<RUN_ID>.yaml  (b0-로 시작하거나 adapter_from이 있으면 학습 없이 추론만)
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
import yaml
CFG = f"/content/sqw/projects/{PROJECT}/runs/{RUN_ID}.yaml"
RUN = yaml.safe_load(open(CFG, encoding="utf-8"))
ADAPTER_FROM = (RUN.get("run") or {}).get("adapter_from")   # 다른 run의 어댑터를 그대로 쓰는 run(학습 없음)
extra = f"--max_steps {SMOKE_STEPS}" if SMOKE_STEPS else ""
import json, pathlib
_st = json.loads(pathlib.Path(RUN_DIR, "status.json").read_text()) if pathlib.Path(RUN_DIR, "status.json").exists() else {}
if RUN_ID.startswith("b0-") or ADAPTER_FROM:
    print("학습 없는 run: 학습 건너뜀", f"(어댑터: {ADAPTER_FROM})" if ADAPTER_FROM else "")
elif _st.get("state") == "trained" and os.path.isdir(f"{RUN_DIR}/adapter"):
    print("이미 학습 완료(step", _st.get("step"), "): 학습 건너뜀. 8번 셀로")   # 체크포인트 없이 다시 돌면 처음부터 학습함
else:
    !cd /content/sqw && python -m sqw.train --config {CFG} --run_dir {RUN_DIR} --project_root {PROJ_DIR} --time_budget_min {TIME_BUDGET_MIN} {extra}
"""),
    ("code", """# 8. 추론 (채점은 로컬에서 Claude가 sqw.score로)
import os, json, pathlib, yaml
CFG = f"/content/sqw/projects/{PROJECT}/runs/{RUN_ID}.yaml"
RUN = yaml.safe_load(open(CFG, encoding="utf-8"))
ADAPTER_FROM = (RUN.get("run") or {}).get("adapter_from")
src_dir = f"{PROJ_DIR}/runs/{ADAPTER_FROM}" if ADAPTER_FROM else RUN_DIR
adapter = f"{src_dir}/adapter"
st = json.loads(pathlib.Path(src_dir, "status.json").read_text()) if pathlib.Path(src_dir, "status.json").exists() else {}
if RUN.get("decision"):  # 판정 확률 run: 확률(1단계) + 취약 답 생성(2단계). 끊기면 이 셀만 다시 실행
    assert st.get("state") == "trained" and os.path.isdir(adapter), f"{src_dir}에 학습 끝난 어댑터가 없습니다"
    for sp in PREDICT_SPLITS:
        gm = ""
        if sp == "test":   # 최종 1회: valid에서 고른 문턱값이 있어야 하고, 그 이상인 행만 취약 답을 만든다
            th = RUN["decision"].get("threshold")
            assert th, "run 설정에 decision.threshold(valid에서 고른 값)가 없습니다"
            import hashlib
            print("test.jsonl sha256", hashlib.sha256(open(f"{PROJ_DIR}/data/test.jsonl", "rb").read()).hexdigest()[:16], "(FROZEN v1: d74b75ee19d17451)")
            gm = f"--gen_min {th}"
        !cd /content/sqw && python -m sqw.predict_prob --config {CFG} --split {sp} --project_root {PROJ_DIR} --adapter {adapter} --out_dir {RUN_DIR}/predictions --time_budget_min {TIME_BUDGET_MIN} {gm}
elif not RUN_ID.startswith("b0-") and not (st.get("state") == "trained" and os.path.isdir(adapter)):
    print("학습이 끝나지 않아 추론을 건너뜀(어댑터 없이 돌리면 학습 전 모델 결과가 됨). 상태:", st.get("state"), "→ 7번 셀부터 다시")
else:
    for sp in PREDICT_SPLITS:
        a = f"--adapter {adapter}" if os.path.isdir(adapter) else ""
        !cd /content/sqw && python -m sqw.predict --config {CFG} --split {sp} --project_root {PROJ_DIR} {a} --out {RUN_DIR}/predictions/{sp}.jsonl
"""),
    ("code", """# 9. 요약 (이 출력을 Claude에게 전달)
!cat {RUN_DIR}/status.json; echo; tail -n 8 {RUN_DIR}/logs/train_log.jsonl 2>/dev/null; wc -l {RUN_DIR}/predictions/*.jsonl; ls -la {RUN_DIR} {RUN_DIR}/predictions 2>/dev/null
"""),
]


# Kaggle(T4 2장): 학습 없는 b0-* 추론만. GPU 한 장에 run 하나씩 동시에 돌린다.
KAGGLE_CELLS = [
    ("md", """# sqw: 베이스라인 추론 (Kaggle, T4 x2)
준비: 오른쪽 설정에서 Accelerator **GPU T4 x2**, Internet **On**, Add Input으로 `valid.jsonl`·`valid_prompt.jsonl`이 든 비공개 데이터셋을 붙입니다.
실행: **Save Version → Save & Run All (Commit)**. 브라우저를 닫아도 돌고, 결과는 그 버전의 Output에 `results.zip`으로 남습니다.
이어하기: 시간이 모자라 멈췄으면 Add Input으로 이 노트북의 지난 Output을 붙이고 다시 Save & Run All 합니다."""),
    ("code", """# 1. 설정: GPU 한 장에 하나씩, 최대 2개
PROJECT = "sllm-qlora-way"
RUNS = ["b0-exaone3.5-7.8b-prompt"]   # 마지막 베이스라인. GPU 1장만 씀
GIT_REF = "main"
TIME_BUDGET_MIN = 600                         # 세션 한도(12시간) 전에 멈추고 결과를 남김
REPO = "https://github.com/jasoncoder111-a11y/sllm-qlora-way"
INPUT, WORK, TMP = "/kaggle/input", "/kaggle/working", "/kaggle/tmp"
assert 1 <= len(RUNS) <= 2 and all(r.startswith("b0-") for r in RUNS), "학습 없는 b0- run만 됩니다"
"""),
    ("code", """# 2. 데이터와 지난 결과 찾기
import os, pathlib, shutil
data = pathlib.Path(TMP, "proj", "data")
data.mkdir(parents=True, exist_ok=True)
for name in ["valid.jsonl", "valid_prompt.jsonl"]:
    # 지난 Output의 predictions/valid.jsonl과 헷갈리지 않게 거른다
    found = [p for p in pathlib.Path(INPUT).rglob(name) if p.parent.name != "predictions"]
    assert found, f"{name} 이 없습니다. Add Input으로 데이터셋을 붙여 주세요"
    shutil.copy(found[0], data / name)
    print(name, sum(1 for _ in open(data / name, encoding="utf-8")), "행")
for run in RUNS:
    dst = pathlib.Path(WORK, "runs", run)
    old = [p.parent.parent for p in pathlib.Path(INPUT).rglob("predictions/valid.jsonl") if p.parent.parent.name == run]
    if old and not dst.exists():
        best = max(old, key=lambda d: (d / "predictions/valid.jsonl").stat().st_size)
        shutil.copytree(best, dst)
        print(run, "지난 결과에서 이어감")
    dst.mkdir(parents=True, exist_ok=True)
"""),
    ("code", """# 3. GPU 확인, 코드 받기, 패키지 설치. 하나라도 실패하면 여기서 멈춘다
import subprocess, sys
def sh(cmd, hint):
    p = subprocess.run(cmd, shell=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(p.stdout[-3000:])
    if p.returncode:
        raise RuntimeError(hint)
    return p.stdout
gpus = sh("nvidia-smi -L", "GPU가 없습니다. Settings > Accelerator를 GPU T4 x2로 바꿔 주세요")
assert gpus.count("GPU ") >= len(RUNS), "GPU가 모자랍니다. Accelerator를 GPU T4 x2로 바꿔 주세요"
sh(f"rm -rf {TMP}/code && git clone -q {REPO} {TMP}/code && cd {TMP}/code && git checkout -q {GIT_REF} && git log -1 --oneline",
   "코드를 받지 못했습니다. 오른쪽 패널에서 Internet을 On으로 바꿔 주세요")
sh(f"{sys.executable} -m pip install -q -r {TMP}/code/requirements-colab.txt", "패키지 설치 실패. 위 출력을 Claude에게 보내 주세요")
sh(f"cd {TMP}/code && PYTHONPATH=src {sys.executable} -c 'import sqw.predict, transformers, peft, bitsandbytes, torch; print(torch.__version__, transformers.__version__)'",
   "패키지를 불러오지 못했습니다. 위 출력을 Claude에게 보내 주세요")
sh(f"df -h {TMP} | tail -1", "디스크 확인 실패")
"""),
    ("code", """# 4. 추론 (GPU마다 run 하나). 한쪽이 실패해도 다른 쪽은 계속 돈다
import subprocess, sys, time
procs, logs, shown = {}, {}, {}
for gpu, run in enumerate(RUNS):
    d = pathlib.Path(WORK, "runs", run)
    logs[run], shown[run] = d / "predict.log", 0
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu), "PYTHONUNBUFFERED": "1", "PYTHONPATH": f"{TMP}/code/src",
           "HF_HOME": f"{TMP}/hf", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "TOKENIZERS_PARALLELISM": "false"}
    cmd = [sys.executable, "-m", "sqw.predict", "--config", f"{TMP}/code/projects/{PROJECT}/runs/{run}.yaml", "--split", "valid",
           "--project_root", f"{TMP}/proj", "--out", str(d / "predictions/valid.jsonl")]
    procs[run] = subprocess.Popen(cmd, env=env, stdout=open(logs[run], "w"), stderr=subprocess.STDOUT)

def show():
    for run, p in logs.items():
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        for l in lines[shown[run]:]:
            print(f"[{run}] {l}", flush=True)
        shown[run] = len(lines)

t0, stopped = time.time(), False
while any(p.poll() is None for p in procs.values()):
    time.sleep(10)
    show()
    if not stopped and time.time() - t0 > TIME_BUDGET_MIN * 60:
        stopped = True
        print("시간 예산이 끝나 멈춥니다. 만든 결과는 남습니다")
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
show()
print({run: p.returncode for run, p in procs.items()}, "(0이면 정상)")
"""),
    ("code", """# 5. 요약과 results.zip (이 출력과 zip을 Claude에게 전달)
for run in RUNS:
    d = pathlib.Path(WORK, "runs", run)
    pred = d / "predictions/valid.jsonl"
    print("==", run, sum(1 for _ in open(pred, encoding="utf-8")) if pred.exists() else 0, "행")
    print((d / "status.json").read_text() if (d / "status.json").exists() else "아직 끝나지 않음. 위 로그를 확인하세요")
print(shutil.make_archive(f"{WORK}/results", "zip", WORK, "runs"))
preds = [pathlib.Path(WORK, "runs", r, "predictions/valid.jsonl") for r in RUNS]
if not any(p.exists() and p.stat().st_size for p in preds):
    raise RuntimeError("두 run 모두 예측이 없습니다. 위 4번 셀 로그를 Claude에게 보내 주세요")
"""),
]


# Kaggle(T4): QLoRA 학습 + valid 추론. GPU 한 장만 쓴다(4bit 모델은 여러 장으로 나누지 않음).
KAGGLE_TRAIN_CELLS = [
    ("md", """# sqw: QLoRA 학습 (Kaggle, T4)
준비: 오른쪽 설정에서 Accelerator **GPU T4 x2**(한 장만 씀), Internet **On**, Add Input으로 `train.jsonl`·`valid.jsonl`이 든 비공개 데이터셋을 붙입니다. `test.jsonl`은 올리지 않습니다.
실행: **Save Version → Save & Run All (Commit)**. 결과는 그 버전의 Output에 `results.zip`으로 남습니다.
이어하기: 시간이 모자라 멈췄으면 Add Input으로 이 노트북의 지난 Output을 붙이고 다시 Save & Run All 합니다(체크포인트에서 이어감)."""),
    ("code", """# 1. 설정
PROJECT = "sllm-qlora-way"
RUN_ID = "r003-gemma4-e4b-oversample"   # projects/<PROJECT>/runs/<RUN_ID>.yaml
SMOKE_STEPS = 0                # 0이면 본 학습. 스모크는 8(가장 긴 행부터 8 step)
GIT_REF = "main"
TIME_BUDGET_MIN = 600          # 학습이 이 시간을 넘으면 저장 후 멈춤(세션 12시간)
REPO = "https://github.com/jasoncoder111-a11y/sllm-qlora-way"
SESSION_MIN = 690              # 세션 12시간에서 설치·저장 여유를 뺀 값. 추론 2단계는 이 안에서 멈춤(다음 버전에서 이어감)
INPUT, WORK, TMP = "/kaggle/input", "/kaggle/working", "/kaggle/tmp"
import time
T0 = time.time()
assert not RUN_ID.startswith("b0-"), "b0- run은 kaggle_baseline.ipynb로 돌립니다"
"""),
    ("code", """# 2. 데이터와 지난 결과 찾기
import hashlib, os, pathlib, shutil
data = pathlib.Path(TMP, "proj", "data")
data.mkdir(parents=True, exist_ok=True)
for name in ["train.jsonl", "valid.jsonl"]:
    found = [p for p in pathlib.Path(INPUT).rglob(name) if p.parent.name != "predictions"]
    assert found, f"{name} 이 없습니다. Add Input으로 데이터셋을 붙여 주세요"
    shutil.copy(found[0], data / name)
    sha = hashlib.sha256((data / name).read_bytes()).hexdigest()
    print(name, sum(1 for _ in open(data / name, encoding="utf-8")), "행", "sha256", sha[:8])
run_dir = pathlib.Path(WORK, "runs", RUN_ID)
old = [p.parent for p in pathlib.Path(INPUT).rglob("status.json") if p.parent.name == RUN_ID]
old.sort(key=lambda d: -len(list((d / "checkpoints").glob("checkpoint-*"))))   # 체크포인트 있는 쪽 먼저(results.zip이 풀려 있어도)
if old and not run_dir.exists():
    ck = sorted(x.name for x in (old[0] / "checkpoints").glob("checkpoint-*") if (x / "trainer_state.json").exists())
    if not ck:   # 처음부터 다시 학습하면 GPU 시간을 통째로 잃으므로 멈춘다
        raise RuntimeError(f"지난 결과({old[0]})에 체크포인트가 없습니다. results.zip을 데이터셋으로 올린 것이 아니라, "
                           "이 노트북 지난 버전의 Output을 Add Input > Notebook Output으로 붙여 주세요")
    shutil.copytree(old[0], run_dir)
    print("지난 결과에서 이어감:", ck)
run_dir.mkdir(parents=True, exist_ok=True)
"""),
    ("code", """# 3. GPU 확인, 코드 받기, 패키지 설치. 하나라도 실패하면 여기서 멈춘다
import subprocess, sys
def sh(cmd, hint):
    p = subprocess.run(cmd, shell=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(p.stdout[-3000:])
    if p.returncode:
        raise RuntimeError(hint)
    return p.stdout
sh("nvidia-smi -L", "GPU가 없습니다. Settings > Accelerator를 GPU T4 x2로 바꿔 주세요")
sh(f"rm -rf {TMP}/code && git clone -q {REPO} {TMP}/code && cd {TMP}/code && git checkout -q {GIT_REF} && git log -1 --oneline",
   "코드를 받지 못했습니다. 오른쪽 패널에서 Internet을 On으로 바꿔 주세요")
sh(f"{sys.executable} -m pip install -q -r {TMP}/code/requirements-colab.txt", "패키지 설치 실패. 위 출력을 Claude에게 보내 주세요")
sh(f"cd {TMP}/code && PYTHONPATH=src {sys.executable} -c 'import sqw.train, sqw.predict, transformers, peft, bitsandbytes, torch; print(torch.__version__, transformers.__version__, peft.__version__)'",
   "패키지를 불러오지 못했습니다. 위 출력을 Claude에게 보내 주세요")
"""),
    ("code", """# 4. 학습 (GPU 0 한 장). 로그는 runs/<RUN_ID>/train.log
import time
ENV = {**os.environ, "CUDA_VISIBLE_DEVICES": "0", "PYTHONUNBUFFERED": "1", "PYTHONPATH": f"{TMP}/code/src",
       "HF_HOME": f"{TMP}/hf", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "TOKENIZERS_PARALLELISM": "false"}
CFG = f"{TMP}/code/projects/{PROJECT}/runs/{RUN_ID}.yaml"
def run_logged(cmd, log):
    with open(log, "a") as f:
        p = subprocess.Popen(cmd, env=ENV, stdout=f, stderr=subprocess.STDOUT)
    shown = 0
    while p.poll() is None:
        time.sleep(15)
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        for l in lines[shown:]:
            if "it/s]" not in l and "s/it]" not in l:   # 진행 막대는 건너뜀
                print(l, flush=True)
        shown = len(lines)
    for l in log.read_text(encoding="utf-8", errors="replace").splitlines()[shown:]:
        print(l, flush=True)
    return p.returncode
import json
st = json.loads((run_dir / "status.json").read_text()) if (run_dir / "status.json").exists() else {}
if st.get("state") == "trained" and (run_dir / "adapter").is_dir():
    print("이미 학습 완료(step", st.get("step"), "): 학습 건너뛰고 추론으로")
else:
    cmd = [sys.executable, "-m", "sqw.train", "--config", CFG, "--run_dir", str(run_dir), "--project_root", f"{TMP}/proj",
           "--time_budget_min", str(TIME_BUDGET_MIN)]
    if SMOKE_STEPS:
        cmd += ["--max_steps", str(SMOKE_STEPS), "--longest_first"]
    rc = run_logged(cmd, run_dir / "train.log")
    print("학습 종료 코드", rc, "(0이면 정상)")
"""),
    ("code", """# 5. valid 추론 (decision이 있는 run은 판정 확률 + 취약 답. 스모크는 3행만)
import json
import yaml
st = json.loads((run_dir / "status.json").read_text()) if (run_dir / "status.json").exists() else {}
DECISION = (yaml.safe_load(open(CFG, encoding="utf-8")) or {}).get("decision")
left = SESSION_MIN - (time.time() - T0) / 60
if st.get("state") == "trained" and (run_dir / "adapter").is_dir() and DECISION and not SMOKE_STEPS:
    # 판정 확률 run: 1단계 확률(약 3.5초/행) + 2단계 취약 답 생성. 시간이 모자라면 2단계를 멈추고 다음 버전에서 이어감
    print(f"남은 세션 시간 약 {left:.0f}분")
    cmd = [sys.executable, "-m", "sqw.predict_prob", "--config", CFG, "--split", "valid", "--project_root", f"{TMP}/proj",
           "--adapter", str(run_dir / "adapter"), "--out_dir", str(run_dir / "predictions"), "--time_budget_min", str(max(5, int(left)))]
    print("추론 종료 코드", run_logged(cmd, run_dir / "predict.log"))
elif st.get("state") == "trained" and (run_dir / "adapter").is_dir():
    cmd = [sys.executable, "-m", "sqw.predict", "--config", CFG, "--split", "valid", "--project_root", f"{TMP}/proj",
           "--adapter", str(run_dir / "adapter"), "--out", str(run_dir / "predictions/valid.jsonl")]
    if SMOKE_STEPS:
        cmd += ["--limit", "3"]
    print("추론 종료 코드", run_logged(cmd, run_dir / "predict.log"))
else:
    print("학습이 끝나지 않아 추론을 건너뜀. 상태:", st.get("state"), st.get("error", ""))
"""),
    ("code", """# 6. 요약과 results.zip (이 출력과 zip을 Claude에게 전달). 체크포인트는 zip에 넣지 않고 Output에만 남김
print((run_dir / "status.json").read_text() if (run_dir / "status.json").exists() else "status.json 없음")
log = run_dir / "logs/train_log.jsonl"
print("\\n".join(log.read_text().splitlines()[-6:]) if log.exists() else "train_log 없음")
for pred in sorted((run_dir / "predictions").glob("*.jsonl")):
    print("예측", pred.name, sum(1 for _ in open(pred, encoding="utf-8")), "행")
pack = pathlib.Path(TMP, "pack", "runs", RUN_ID)
shutil.rmtree(pack.parent.parent, ignore_errors=True)
shutil.copytree(run_dir, pack, ignore=shutil.ignore_patterns("checkpoints"))
print(shutil.make_archive(f"{WORK}/results", "zip", pack.parent.parent, "runs"))
if st.get("state") == "failed" or not (run_dir / "status.json").exists():
    raise RuntimeError("학습이 실패했습니다. 위 4번 셀 로그를 Claude에게 보내 주세요")
"""),
]

def build(src_cells=CELLS) -> dict:
    cells = []
    for kind, src in src_cells:
        c = {"cell_type": "markdown" if kind == "md" else "code", "metadata": {},
             "source": src.strip("\n").splitlines(keepends=True)}
        if kind == "code":
            c.update(execution_count=None, outputs=[])
        cells.append(c)
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"accelerator": "GPU", "colab": {"provenance": []},
                         "kernelspec": {"name": "python3", "display_name": "Python 3"}}}


if __name__ == "__main__":
    for name, src_cells in (("train.ipynb", CELLS), ("kaggle_baseline.ipynb", KAGGLE_CELLS),
                            ("kaggle_train.ipynb", KAGGLE_TRAIN_CELLS)):
        out = Path(__file__).with_name(name)
        out.write_text(json.dumps(build(src_cells), ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", out)
