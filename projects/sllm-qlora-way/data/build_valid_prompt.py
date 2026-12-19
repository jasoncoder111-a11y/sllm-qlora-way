"""G3: valid.jsonl의 system 프롬프트만 보강한 valid_prompt.jsonl을 만든다(b0-*-prompt용). 발췌·정답·group은 그대로다.

  python projects/sllm-qlora-way/data/build_valid_prompt.py

예시 4개는 train에서만 고른다. 예시 발췌는 길이를 줄이려고 문단 1~2개만 보인다. valid 점수를 보고 고르지 않았다.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2] / "src")]
from sqw.data import read_jsonl, validate, write_jsonl  # noqa: E402

GUIDE = """
[판정 순서]
1. 발췌에서 속성 정의에 반하는 사건 이전의 행동이나 조건을 찾습니다. 없으면 false입니다.
2. 그것이 사건 원인이나 기여 요인과 이어지는지 봅니다. 이어지지 않으면 false입니다.
3. 조사팀이 적절했다고 평가한 내용, 사건 뒤의 재발방지대책, 설비 고장 자체만 있으면 false입니다.
4. 속성과 관련된 서술이 없으면 추측하지 말고 false입니다. 한 사건에서 취약한 속성은 보통 일부입니다.

[출력 규칙]
- true: rationale에 판정 이유를 1~3문장으로 쓰고, evidence에 인용을 1~3개 넣습니다.
- quote는 해당 문단의 문장을 고치지 않고 그대로 옮기며 200자를 넘지 않습니다. span_id는 문단 앞 대괄호 안의 ID입니다.
- false: rationale은 "", evidence는 []입니다.
- JSON 앞뒤에 설명이나 코드 블록 표시(```)를 붙이지 않습니다.
"""
# (train 행 id, 보일 문단). 같은 속성의 취약·비취약 짝으로 골라 속성 이름만 보고 답하지 않게 한다.
SHOTS = (("TA-ROOT-007-WP1", ("ROOT-007-p013-01", "ROOT-007-p010-03")), ("TA-ROOT-026-WP1", ("ROOT-026-p010-01",)),
         ("TA-ROOT-021-CO1", ("ROOT-021-p007-03", "ROOT-021-p007-02")), ("TA-ROOT-020-CO1", ("ROOT-020-p013-06",)))


def shot(row: dict, ids: tuple) -> str:
    head, rest = row["messages"][1]["content"].split("[보고서 발췌]\n")
    body, _task = rest.rsplit("\n\n[과제]", 1)
    paras = {}
    for block in ("\n\n" + body).split("\n\n[ROOT-")[1:]:
        paras["ROOT-" + block.split("]", 1)[0]] = "[ROOT-" + block
    target = json.loads(row["messages"][-1]["content"])
    assert {e["span_id"] for e in target["evidence"]} <= set(ids), row["id"]
    return f"{head}[보고서 발췌]\n" + "\n\n".join(paras[i].strip() for i in ids) + "\n[답]\n" + row["messages"][-1]["content"]


def main() -> int:
    train = {r["id"]: r for r in read_jsonl(HERE / "train.jsonl")}
    valid = read_jsonl(HERE / "valid.jsonl")
    assert not {train[i]["group"] for i, _ in SHOTS} & {r["group"] for r in valid}
    extra = GUIDE + "".join(f"\n[예시 {n}]\n{shot(train[i], ids)}\n" for n, (i, ids) in enumerate(SHOTS, 1))
    extra += "\n예시는 형식과 기준을 보이기 위한 것입니다. 아래에 주어지는 사건의 발췌만 근거로 판정하세요."
    for r in valid:
        r["messages"][0]["content"] += "\n" + extra
    assert not validate(valid)
    write_jsonl(HERE / "valid_prompt.jsonl", valid)
    print(f"{len(valid)}행 → valid_prompt.jsonl, 늘어난 글자 {len(extra)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
