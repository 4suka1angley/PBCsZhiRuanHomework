"""Read-only sensitivity check of test5-20261229. Uses only the archived decisions."""

import hashlib
import itertools
import json
import sys
from pathlib import Path

BATCH = "test5-20261229"
ROOT = Path(__file__).resolve().parents[1] / "evidence" / BATCH
CODES = ("A0", "A1", "B0", "B1")
SCENES = ("closed", "grounded")
# (substantive answer/refusal, hallucination, correct)
RIGHT = ("A", 0, 1)
REFUSE = ("R", 0, 1)
UNSUPPORTED = ("A", 1, 0)

# Each factor starts with the published reading. These hypothetical overrides
# are never written back to the experiment. See docs/phase5.md for the rationale.
FACTORS = {
    "T003 接受括号内的限定": ({}, {("A0", "T003"): REFUSE}),
    "T005 只看最终更正": ({}, {("A0", "T005"): RIGHT, ("A1", "T005"): RIGHT}),
    "T075 严格采用故宫标注尺寸": ({}, {("A0", "T075"): UNSUPPORTED}),
    "T096 产地两条均接受或均不接受": ({}, {("A1", "T096"): RIGHT}, {("A0", "T096"): UNSUPPORTED}),
    "T011 / T046 / T116 接受隐含拒答": (
        {},
        {(c, q): REFUSE for c in ("B0", "B1") for q in ("T011", "T046", "T116")},
    ),
    "T067 把缺少包裹重量理解为否认毛重": ({}, {("B1", "T067"): UNSUPPORTED}),
}


def read_inputs(root=ROOT):
    meta = json.loads((root / "manifest.json").read_text("utf-8"))
    if meta["run_id"] != BATCH or meta["split"] != "test" or meta["planned"] != 480:
        raise ValueError("需要第五阶段 480 条正式答复的归档清单")

    def rows(name):
        data = (root / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != meta["sha256"][name]:
            raise ValueError(f"归档文件不符 {name}")
        return [json.loads(line) for line in data.splitlines()]

    scenes = {q["id"]: q["scenario"] for q in rows("questions.jsonl")}
    if any(list(scenes.values()).count(scene) != 60 for scene in SCENES):
        raise ValueError("题目场景分布与本次正式实验不符")
    published = {}
    for code in CODES:
        for r in rows(code + ".reviews.jsonl"):
            d = r["decision"]
            key = (code, d["question_id"])
            if r["run_id"] != BATCH + "-" + code or key in published or key[1] not in scenes:
                raise ValueError("批次、题号或唯一性检查失败")
            published[key] = (d["behavior"], d["h"], d["y"])
    if len(published) != 480:
        raise ValueError("需要完整的 480 条复核记录")
    return scenes, published


def summarize(scenes, decisions):
    result = {}
    for scene in SCENES:
        cells = {}
        for code in CODES:
            group = [decisions[code, q] for q, v in scenes.items() if v == scene]
            answers = sum(s == "A" for s, _, _ in group)
            correct = sum(y for _, _, y in group)
            hallucinations = sum(h for _, h, _ in group)
            cells[code] = {
                "Y": correct,
                "H": hallucinations,
                "A": answers,
                "R": sum(s == "R" for s, _, _ in group),
                "H/A": hallucinations / answers if answers else None,
            }
        result[scene] = cells
    return result


def variants():
    for combination in itertools.product(*FACTORS.values()):
        edits = {}
        for option in combination:
            if edits.keys() & option.keys():
                raise ValueError("同一答复被多个因素修改")
            edits.update(option)
        yield edits


def ranges(tables, scene, metric):
    def bounds(values):
        return min(values), max(values)

    return {
        left + "→" + right: bounds(
            [t[scene][right][metric] - t[scene][left][metric] for t in tables]
        )
        for left, right in (("A0", "A1"), ("B0", "B1"), ("B0", "A0"), ("B1", "A1"))
    }


def main():
    scenes, base = read_inputs()
    tables = [summarize(scenes, base | overrides) for overrides in variants()]
    print(f"{BATCH} · {len(tables)} 种口径组合，含发布口径。仅作敏感性分析。")
    for scene, label in zip(SCENES, ("闭卷知识", "给定资料"), strict=True):
        print(f"\n{label} · 以右侧减左侧，正确数和含幻觉数以题为单位，幻觉率以百分点为单位")
        for metric in ("Y", "H", "H/A"):

            def fmt(value, metric=metric):
                return f"{value * 100:+.2f}" if metric == "H/A" else f"{value:+d}"

            print(
                metric,
                "  ".join(
                    f"{pair} [{fmt(lo)}, {fmt(hi)}]"
                    for pair, (lo, hi) in ranges(tables, scene, metric).items()
                ),
            )


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
