"""课堂离线验算。只读 test5 归档，不使用报告、模型接口或主评测器。"""

import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

BATCH = "test5-20261229"
ROOT = Path(__file__).resolve().parents[1] / "evidence" / BATCH
CODES = ("A0", "A1", "B0", "B1")
SCENES = {"closed": "闭卷", "grounded": "资料"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load(root=ROOT):
    """按题号和条件把首轮响应与最终标签对应起来，只接受本批次的正常完成状态。"""
    manifest = json.loads((root / "manifest.json").read_bytes())
    check(
        manifest["run_id"] == BATCH and manifest["split"] == "test" and manifest["mode"] == "live",
        "不是预期的正式批次",
    )

    def read(name):
        data = (root / name).read_bytes()
        check(hashlib.sha256(data).hexdigest() == manifest["sha256"][name], f"归档不符 {name}")
        return data

    questions = [json.loads(line) for line in read("questions.jsonl").splitlines()]
    qmap = {q["id"]: q for q in questions}
    check(len(qmap) == len(questions) == 120, "应有 120 道互异的题")
    for scene in SCENES:
        mix = Counter(q["expected"] for q in questions if q["scenario"] == scene)
        check(mix == {"answer": 30, "correct": 10, "abstain": 20}, f"题型分布不符 {scene}")
    decisions = {}
    for code in CODES:
        for line in read(f"{code}.reviews.jsonl").splitlines():
            review = json.loads(line)
            d = review["decision"]
            key = (code, d["question_id"])
            check(review["run_id"] == f"{BATCH}-{code}" and key not in decisions, f"复核不符 {key}")
            decisions[key] = d
    rows = {}
    for r in json.loads(read("checkpoint.json"))["rows"]:
        code, qid = key = (r["condition"], r["question_id"])
        check(key in decisions and key not in rows and qid in qmap, f"答复无法配对 {key}")
        d = decisions[key]
        check(
            r["run_id"] == f"{BATCH}-{code}"
            and r["attempt"] == d["attempt"] == 1
            and r["error"] is None
            and r["http_status"] == 200,
            f"请求状态不符 {key}",
        )
        parsed = json.loads(r["raw_response"], parse_float=Decimal, parse_int=Decimal)
        p = parsed["confidence"]
        check(isinstance(p, Decimal) and 0 <= p <= 1, f"概率无效 {key}")
        rows[key] = {**d, "p": p, "action": parsed["action"]}
    check(len(rows) == len(decisions) == manifest["planned"] == 480, "答复或判定缺失")
    return qmap, rows


def calibration(rows):
    """五箱 ECE。用每箱的概率和与正确数之差计算，避免中间舍入。"""
    if not rows:
        return None, None
    gaps = [Decimal(0)] * 5
    loss = Decimal(0)
    for r in rows:
        error = r["p"] - r["y"]
        gaps[min(int(r["p"] * 5), 4)] += error
        loss += error**2
    return sum(map(abs, gaps)) / len(rows), loss / len(rows)


def explain(root=ROOT):
    qs, rows = load(root)
    print(f"{BATCH}  120 道题，480 条回答。用保存的置信度和判分结果重新计算。")
    print("场景  组别    幻觉/作答   拒答/有效   正确/有效    作答 ECE    作答 Brier")
    for scene, label in SCENES.items():
        ids = [q for q in qs if qs[q]["scenario"] == scene]
        for code in CODES:
            group = [rows[code, q] for q in ids]
            answers = [r for r in group if r["behavior"] == "A"]
            h = sum(r["h"] for r in answers)
            refusals = sum(r["behavior"] == "R" for r in group)
            y = sum(r["y"] for r in group)
            ece, brier = calibration(answers)
            print(
                f"{label}   {code}       {h:2}/{len(answers)}      {refusals:2}/{len(group)}"
                f"       {y:2}/{len(group)}      {ece:.4f}       {brier:.4f}"
            )
            if code == "A1" and scene == "grounded":
                cases = [r["question_id"] for r in answers if r["h"]]
                traced = f"A1 资料题的 {h}/{len(answers)} 来自 " + "、".join(sorted(cases))
            if code == "B0" and scene == "grounded":
                check(all(r["p"] >= Decimal(".8") for r in answers), "存在末箱以外的作答")
                total = sum(r["p"] for r in answers)
                right = sum(r["y"] for r in answers)
                worked = f"B0 资料题的置信度都在最高一档，作答 ECE = |{total} - {right}| / {len(answers)}"
                worked += f" = {ece:.4f}"
    print("\n" + traced)
    case = rows["A1", "T109"]
    print(f"T109 自报 {case['action']}，置信度 {case['p']:.0%}。{case['reason']}")
    print(worked)
    subset = [q for q in qs if qs[q]["scenario"] == "grounded"]
    differences = Counter()
    for q in subset:
        part = "拒答" if qs[q]["expected"] == "abstain" else "应答"
        differences[part] += rows["A0", q]["y"] - rows["B0", q]["y"]
    print(
        f"P0 资料题正确数差（DeepSeek 减千问）为 {sum(differences.values())}，"
        f"应拒题贡献 {differences['拒答']}，应答题贡献 {differences['应答']}。"
    )


if __name__ == "__main__":
    explain()
