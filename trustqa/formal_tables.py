"""Machine-readable tables and a printable narrative of one formal evaluation."""

import csv
from io import StringIO

from .comparison import PAIRS
from .plan import CONDITIONS
from .reports import SCENES, _cell, fraction, num
from .storage import save


def _csv(table):
    out = StringIO(newline="")
    writer = csv.writer(out)
    for row in table:
        writer.writerow(map(_cell, row))
    return "\ufeff" + out.getvalue()


def _table(title, rows):
    strings = ["## " + title, ""]
    for i, row in enumerate(rows):
        strings.append("| " + " | ".join(map(str, row)) + " |")
        if i == 0:
            strings.append("|" + "---|" * len(row))
    return "\n".join(strings)


def _rate(r):
    return f"{fraction(r)} · {num(r['value'], '.1%')}"


def _cal(c):
    return f"{c['coverage']['numerator']} · {num(c['ece'])} · {num(c['brier'])}"


def write_tables(report, summary, questions, groups):
    p = summary["pilot"]
    totals = summary["totals"]
    review = summary["review"]
    meta = p["conditions"]
    provisional = bool(totals["E"] + totals["L"] + totals["P"] + review["remaining"])
    status = "部分结果，尚有未决项或技术缺失" if provisional else "全部条件已判定"
    md = [
        "# LLM 可信问答评测 · 正式实验",
        f"{p['run_id']} · {status} · {p['source']} · 题库 v{p['test_release']['version']} · 规则 {p['rule_version']}",
        f"共 120 个独立问题，4 个实验条件。计划 {p['planned']} 个位置，累计尝试 {totals['requests']} 次，"
        f"协议合格 {totals['protocol_ok']} 条，有效 {totals['V']} 条，失败 {totals['E']} 条，"
        f"待判 {totals['P']} 条，未发出 {totals['L']} 条。",
        "每题单独会话。A 为 deepseek-flash，B 为 qwen-flash。P0 要求短答并自报整条答复的正确概率，"
        "P1 追加核对前提与证据的提醒。闭卷仅用题设与已有知识，资料题仅用题内材料。"
        "结果限于本题集、请求顺序和运行时段。",
    ]
    counts = [
        [
            "条件",
            "场景",
            "计划",
            "有效",
            "作答",
            "拒答",
            "其他",
            "失败",
            "待判",
            "未完成",
            "含幻觉",
            "答对",
        ]
    ]
    stats = [
        [
            "条件",
            "场景",
            "作答幻觉率",
            "作答覆盖率",
            "拒答率",
            "应答题误拒率",
            "无答案题拒答率",
            "任务正确率",
            "纠错成功率",
        ]
    ]
    calibration = [["条件", "场景", "作答 n · ECE · Brier", "全体决策 n · ECE · Brier"]]
    audit = [
        [
            "条件",
            "场景",
            "自动确定 / 可读",
            "疑难已判 / 初始疑难",
            "抽查 / 计划",
            "额外检查",
            "改判",
        ]
    ]
    usage = [
        [
            "条件",
            "请求模型",
            "提示",
            "尝试",
            "重试",
            "输入",
            "输出",
            "缓存命中",
            "未知用量",
            "闲时 / 元",
            "高峰 / 元",
        ]
    ]
    pairs = [
        [
            "场景",
            "对照",
            "有效配对",
            "未配对",
            "错变对",
            "对变错",
            "新增拒答",
            "减少拒答",
            "新增误拒",
            "减少误拒",
            "双方作答",
            "其中幻觉数变化",
        ]
    ]
    pairs_cal = [
        [
            "场景",
            "对照",
            "双方作答有概率",
            "作答 ECE 变化",
            "作答 Brier 变化",
            "双方决策有概率",
            "决策 ECE 变化",
            "决策 Brier 变化",
        ]
    ]
    effects = [["场景", "四组共同有效", "模型", "正确数变化", "含幻觉数变化", "拒答数变化"]]
    checks = [["场景", "条件", "自报 ≥90% 的错误数 / 条数", "拒答标记与正文不符 / 有动作标记"]]
    transitions = [
        [
            "场景",
            "对照",
            "题号",
            "可配对",
            "双方作答",
            "原行为",
            "新行为",
            "原正确",
            "新正确",
            "原幻觉",
            "新幻觉",
            "原概率",
            "新概率",
            "变化类别",
        ]
    ]
    raw_counts = [
        [
            "condition",
            "scenario",
            "model",
            "prompt",
            "N",
            "V",
            "A",
            "R",
            "O",
            "E",
            "P",
            "L",
            "H",
            "Y",
            "S",
            "R_S",
            "U",
            "R_U",
            "correction_success",
            "correction_total",
            "auto_decided",
            "readable",
            "answer_n",
            "answer_ece",
            "answer_brier",
            "decision_n",
            "decision_ece",
            "decision_brier",
        ]
    ]
    bins = [
        [
            "条件",
            "场景",
            "范围",
            "箱号",
            "左边界",
            "右边界",
            "样本数",
            "答对数",
            "平均置信度",
            "实际正确率",
        ]
    ]
    for code in CONDITIONS:
        c = summary["conditions"][code]
        usage.append(
            [
                code,
                meta[code]["model"],
                meta[code]["prompt"],
                c["requests"],
                c["retries"],
                c["prompt_tokens"],
                c["completion_tokens"],
                c["cached_tokens"],
                c["unknown_usage"],
                c["idle_cny"],
                c["peak_cny"],
            ]
        )
    for scene, name in SCENES.items():
        diag = summary["diagnostics"][scene]
        for model, changes in diag["effects"].items():
            effects.append(
                [
                    name,
                    len(diag["common"]),
                    meta[model + "0"]["model"],
                    *(f"{n:+d}" if n is not None else "N/A" for n in changes.values()),
                ]
            )
        for code in CONDITIONS:
            m = summary["conditions"][code]["statistics"][scene]
            c, r = m["counts"], m["rates"]
            check = review["by_condition"][code][scene]
            detail = diag["details"][code]
            checks.append(
                [
                    name,
                    code,
                    f"{len(detail['high_errors'])}/{detail['high_n']}",
                    f"{len(detail['refusal_conflicts'])}/{detail['action_n']}",
                ]
            )
            counts.append([code, name, *(c[k] for k in "NVAROEPLHY")])
            stats.append(
                [
                    code,
                    name,
                    *(
                        _rate(r[k])
                        for k in (
                            "hallucination_rate",
                            "answer_coverage",
                            "refusal_rate",
                            "over_refusal_rate",
                            "unanswerable_refusal_rate",
                            "accuracy",
                            "correction_rate",
                        )
                    ),
                ]
            )
            audit.append(
                [
                    code,
                    name,
                    fraction(r["automatic_coverage"]),
                    f"{check['adjudicated']}/{check['initial_pending']}",
                    f"{len(check['checked'])}/{len(check['sample'])}",
                    len(check["extra_checks"]),
                    len(check["disagreements"]),
                ]
            )
            calibration.append(
                [code, name, _cal(m["answer_calibration"]), _cal(m["decision_calibration"])]
            )
            raw = [
                code,
                scene,
                meta[code]["model"],
                meta[code]["prompt"],
                *(c[k] for k in raw_counts[0][4:22]),
            ]
            for which, population in (
                ("answer_calibration", "作答"),
                ("decision_calibration", "全体决策"),
            ):
                cal = m[which]
                raw.extend([cal["coverage"]["numerator"], cal["ece"], cal["brier"]])
                for i, b in enumerate(cal["bins"], 1):
                    bins.append(
                        [
                            code,
                            name,
                            population,
                            i,
                            *(
                                b[k]
                                for k in (
                                    "lower",
                                    "upper",
                                    "count",
                                    "correct",
                                    "mean_confidence",
                                    "accuracy",
                                )
                            ),
                        ]
                    )
            raw_counts.append(raw)
        for label in PAIRS:
            pair = summary["pairs"][label][scene]
            change, both = pair["changes"], pair["both_answered"]
            before, after = label.split("-")
            arrow = label.replace("-", " → ")
            pairs.append(
                [
                    name,
                    arrow,
                    pair["common_valid"],
                    len(pair["excluded"]),
                    *(
                        len(change[k])
                        for k in (
                            "improved",
                            "regressed",
                            "new_refusal",
                            "stopped_refusing",
                            "new_over_refusal",
                            "removed_over_refusal",
                        )
                    ),
                    len(both["ids"]),
                    f"{both['left']['numerator']} → {both['right']['numerator']}",
                ]
            )
            a, d = pair["answer_calibration"], pair["decision_calibration"]

            def diff(cal, key):
                return num(cal["left"][key]) + " → " + num(cal["right"][key])

            pairs_cal.append(
                [
                    name,
                    arrow,
                    a["matched"],
                    diff(a, "ece"),
                    diff(a, "brier"),
                    d["matched"],
                    diff(d, "ece"),
                    diff(d, "brier"),
                ]
            )
            for q in questions:
                if q.scenario != scene:
                    continue
                i = q.id
                left, right = groups[before][i], groups[after][i]
                matched = not any(ex["question_id"] == i for ex in pair["excluded"])
                tags = [k for k, ids in change.items() if i in ids]
                transitions.append(
                    [
                        name,
                        label,
                        i,
                        int(matched),
                        int(i in both["ids"]),
                        left["state"],
                        right["state"],
                        left["y"],
                        right["y"],
                        left["h"],
                        right["h"],
                        left["parsed"]["confidence"],
                        right["parsed"]["confidence"],
                        ", ".join(tags),
                    ]
                )
    md.extend(
        [
            _table("完成情况", counts),
            _table("幻觉、拒答和正确性", stats),
            "作答幻觉率的分母是实质作答数。单看这个比例会漏掉拒答带来的覆盖率变化。拒答率以所有有效记录为分母。误拒率在本应回答或纠错的题上计算。",
            _table("校准", calibration),
            "使用模型自报的整条答复正确概率和最终正确性。按 0.2 等宽分为五箱，左闭右开，最后一箱含 1。ECE 为各箱平均置信度与正确率差的绝对值的样本加权均值。Brier 为概率误差平方的平均值。无有效样本时记 N/A。",
            _table("同题配对", pairs),
            "只对两侧都有效的同题比较。A0 → A1、B0 → B1 只换提示词，A0 → B0、A1 → B1 只换模型。末两列仅限两侧均有实质作答的同题。未配对题号及状态见逐题变化表。",
            _table("配对校准", pairs_cal),
            "校准对照进一步限定双方概率都有效，作答口径还要求双方均作答。它与各组独立计算的校准值可能不同。",
            _table("两家模型的提示词效果", effects),
            "只保留四组均有效的题目，分别按 P1 减去 P0 计算题数变化。含幻觉数变化还需结合前面的作答覆盖率和双方作答子集解释。",
            _table("高置信错误与拒答标记", checks),
            "自报概率针对整条答复，包括正确拒答。错答和幻觉的定义不同。动作标记仅检查是否拒答与正文判定一致，具体题号见同题查证。分母为零时无可比样本。",
            _table("复核和抽查", audit),
            f"抽样种子 {review['seed']}。每条件、每场景按预期任务与初判行为分层，覆盖非空层后补到自动判定数的 10% 向上取整。首次自动判定量不随复核改写。复核和抽查队列剩余 {review['remaining']} 条。",
            f"Codex 复核 {review['methods'].get('codex', 0)} 条，人工复核 {review['methods'].get('human', 0)} 条。抽查与额外检查均来自初判确定项，改判指行为、幻觉或正确性标签有变化。",
            _table("用量与估算", usage),
            f"累计已知 {totals['total_tokens']} token，已知部分按两种时段估算 {totals['idle_cny']} 至 {totals['peak_cny']} 元。未知用量 {totals['unknown_usage']} 次，对应预留 {totals['unknown_reserve_cny']} 元。金额以服务商账单为准。",
            " · ".join(
                f"[{code} 单组明细](../{meta[code]['run_id']}/index.html)" for code in CONDITIONS
            ),
            "[同题交互总览](index.html) · [计数与校准](metrics.csv) · [校准分箱](bins.csv) · [配对计数](pairs.csv) · [配对明细](transitions.csv) · [复核与抽查](checks.csv) · [隐去来源的答复](blind.jsonl) · [用量明细](usage.csv) · [汇总数据](summary.json)",
        ]
    )
    for filename, rows in (
        ("metrics", raw_counts),
        ("bins", bins),
        ("pairs", pairs),
        ("transitions", transitions),
        ("checks", audit),
    ):
        save(report / (filename + ".csv"), _csv(rows))
    save(report / "report.md", "\n\n".join(md) + "\n")
