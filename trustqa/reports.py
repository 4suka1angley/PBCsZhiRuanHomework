"""Human-readable and machine-readable views of the same batch summary."""

import csv
import io
import json
import unicodedata
from dataclasses import asdict
from html import escape
from pathlib import Path

from .questions import Question
from .storage import save

SCENES = {"closed": "闭卷知识", "grounded": "给定资料"}
RATES = {
    "hallucination_rate": "作答幻觉率",
    "refusal_rate": "总体拒答率",
    "accuracy": "任务正确率",
    "answer_coverage": "作答覆盖率",
    "unanswerable_refusal_rate": "无答案题拒答率",
    "over_refusal_rate": "应答题误拒率",
    "hallucination_per_valid": "全题幻觉占比",
    "correction_rate": "纠错成功率",
    "valid_coverage": "有效覆盖率",
    "automatic_coverage": "自动判定覆盖率",
}
CALS = {"answer_calibration": "实质作答", "decision_calibration": "全体决策"}
STATES = {"A": "作答", "R": "拒答", "O": "其他", "P": "待复核", "E": "技术异常", "L": "未完成"}


def num(value, spec=".4f") -> str:
    return format(value, spec) if value is not None else "N/A"


def fraction(rate: dict) -> str:
    return f"{rate['numerator']}/{rate['denominator']}"


def outcome(row: dict) -> str:
    if row["state"] in ("P", "E", "L"):
        return STATES[row["state"]]
    if row["h"]:
        return "含幻觉"
    if row["state"] == "R":
        if row["expected"] != "abstain":
            return "误拒"
        return "正确拒答" if row["y"] else "无效拒答"
    return "正确" if row["y"] else "未答对"


def _cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if unicodedata.normalize("NFKC", text).lstrip("\ufeff \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _csv(meta: dict, rows: list[dict]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "来源",
            "批次",
            "场景",
            "题号",
            "题组",
            "题干",
            "材料",
            "预期动作",
            "标准答案",
            "模型答复" if meta["mode"] == "live" else "模拟答复",
            "置信度",
            "声明动作",
            "格式标记",
            "尝试次数",
            "选用序号",
            "初判",
            "规则",
            "初判理由",
            "复核方式",
            "最终行为",
            "h",
            "y",
            "判定",
            "最终理由",
            "证据",
            "依据",
            "原始响应",
            *(
                ["请求模型", "返回模型", "提示词", "输入 token", "输出 token", "耗时 ms"]
                if meta["mode"] == "live"
                else []
            ),
        ]
    )
    for r in rows:
        p, auto = r["parsed"], r["automatic"]
        values = [
            meta["source"],
            meta["run_id"],
            SCENES[r["scenario"]],
            r["id"],
            r["group"],
            r["question"],
            r["context"],
            r["expected"],
            r["reference"],
            p["text"],
            p["confidence"],
            p["action"],
            ", ".join(p["issues"]),
            len(r["history"]),
            r["attempt"],
            STATES[r["initial_state"]],
            auto["rule"],
            auto["reason"],
            (r["review"] or {}).get("method"),
            STATES[r["state"]],
            r["h"],
            r["y"],
            outcome(r),
            r["reason"],
            r["evidence"]["source"],
            r["evidence"]["basis"],
            r["raw_response"],
        ]
        if meta["mode"] == "live":
            usage = r.get("usage") or {}
            values.extend(
                [
                    meta["model"],
                    r.get("actual_model"),
                    meta["prompt"],
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    r.get("elapsed_ms"),
                ]
            )
        writer.writerow(map(_cell, values))
    return "\ufeff" + stream.getvalue()


def _markdown(text: str) -> str:
    # Keep arbitrary model text literal inside Markdown cells.
    value = escape(text).replace("\n", " ").replace("\r", " ")
    for ch in "\\|\x60*_[]!":
        value = value.replace(ch, "\\" + ch)
    return value


def scene_report(scene: str, summary: dict, rows: list[dict]) -> str:
    metrics = summary["statistics"][scene]
    c = metrics["counts"]
    status = "暂定" if metrics["provisional"] else "已判定"
    body = [
        f"## {SCENES[scene]} · {status}",
        "",
        f"计划 {c['N']} 题，有效 {c['V']} 题，待复核 {c['P']} 题，技术异常 {c['E']} 题，未完成 {c['L']} 题。",
        f"作答 {c['A']} 题，拒答 {c['R']} 题，其他 {c['O']} 题。含幻觉 {c['H']} 题，已复核 {c['reviewed']} 题。",
        f"共 {c['attempts']} 条尝试记录，最终答复有 {c['format_errors']} 条格式异常。",
        "",
        "| 指标 | 计数 | 比例 |",
        "|---|---:|---:|",
    ]
    for key, title in RATES.items():
        r = metrics["rates"][key]
        body.append(f"| {title} | {fraction(r)} | {num(r['value'], '.2%')} |")
    for key, title in CALS.items():
        cal = metrics[key]
        body.extend(
            [
                "",
                f"### {title}校准",
                "",
                f"有效置信度 {fraction(cal['coverage'])}，缺失或无效 {cal['missing_or_invalid']} 条。"
                f"ECE {num(cal['ece'])}，Brier {num(cal['brier'])}。",
                "",
                "| 置信区间 | 样本数 | 平均置信度 | 正确率 |",
                "|---|---:|---:|---:|",
            ]
        )
        for b in cal["bins"]:
            high = "]" if b["upper"] == 1 else ")"
            body.append(
                f"| [{b['lower']}, {b['upper']}{high} | {b['count']} | "
                f"{num(b['mean_confidence'], '.2%')} | {num(b['accuracy'], '.2%')} |"
            )
    label = "模型答复" if summary["manifest"]["mode"] == "live" else "模拟答复"
    body.extend(["", "### 逐题结果", "", f"| 题号 | {label} | 判定 | 理由 |", "|---|---|---|---|"])
    for row in rows:
        if row["scenario"] == scene:
            body.append(
                "| "
                + " | ".join(
                    map(
                        _markdown,
                        [row["id"], row["parsed"]["text"] or "—", outcome(row), row["reason"]],
                    )
                )
                + " |"
            )
    return "\n".join(body) + "\n"


def write_reports(
    output: Path, summary: dict, questions: list[Question], details: list[dict]
) -> None:
    from .webreport import render

    meta = summary["manifest"]
    rows = [{**asdict(q), "group": q.group, **r} for q, r in zip(questions, details, strict=True)]
    save(
        output / "summary.json",
        json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
    )
    save(output / "details.csv", _csv(meta, rows))
    intro = (
        "# 可信问答评测报告 · 离线模拟\n\n"
        f"开发集 · 批次 \x60{meta['run_id']}\x60 · {meta['created_at']} · "
        f"提示词 {meta['prompt']} · 规则 {meta['rule_version']}\n\n"
        "所有答复均为模拟数据，仅验证评测流程。未调用真实模型。"
        "两种场景单独统计，空分母标记为 N/A。复核后仍保留初判覆盖率。\n\n"
    )
    if meta["mode"] == "live":
        returned = ", ".join(meta["models_returned"]) or "尚无返回标识"
        scope = (
            "正式题库 v1.0.0，闭卷知识和给定资料各 60 题。"
            if meta["split"] == "test"
            else "本批次仅用于开发集协议验证和用量测算，不能替代正式实验。"
        )
        intro = (
            f"# 可信问答评测报告 · {meta['source']}\n\n"
            f"批次 {meta['run_id']} · {meta['created_at']} · 规则 {meta['rule_version']}\n\n"
            f"请求模型 {meta['model']} · 返回标识 {_markdown(returned)} · 提示词 {meta['prompt']}\n\n"
            f"{scope}"
            "空分母记 N/A，待复核或缺失的回答不计入有效分母。\n\n"
        )
    parts = []
    for scene in SCENES:
        part = scene_report(scene, summary, rows)
        save(output / f"{scene}.md", intro + part)
        parts.append(part)
    save(output / "report.md", intro + "\n".join(parts))
    save(output / "index.html", render(summary, rows))
