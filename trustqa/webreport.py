"""Build a single-file, offline HTML report. Escape all free-form values."""

import base64
import hashlib
from html import escape
from pathlib import Path
from string import Template

from .metrics import RATE_GROUPS
from .reports import CALS, RATES, SCENES, STATES, fraction, num, outcome

TEMPLATES = Path(__file__).with_name("templates")
EXPECTED = {"answer": "回答", "correct": "纠错", "abstain": "拒答"}
ISSUES = {
    "code_fence": "含代码围栏",
    "plain_text": "纯文本",
    "missing_confidence": "缺失置信度",
    "invalid_confidence": "无效置信度",
    "extra_fields": "多余字段",
    "invalid_action": "动作异常",
    "invalid_json": "结构不明确",
    "missing_text": "缺少文本字段",
    "empty_response": "空响应",
}


def _scene(name: str) -> str:
    return f'<span class="legend {name}"><i></i>{SCENES[name]}</span>'


def _rates(stats: dict, names: list[str]) -> str:
    parts = ['<table class="rates"><thead><tr><th>评测指标</th>']
    parts.extend(f"<th>{_scene(scene)}</th>" for scene in SCENES)
    parts.append("</tr></thead><tbody>")
    for key in names:
        parts.append(f'<tr><th scope="row">{RATES[key]}</th>')
        for scene in SCENES:
            rate = stats[scene]["rates"][key]
            p = num(rate["value"], ".1%")
            bar = "" if p == "N/A" else f'<span class="bar-bg"><i style="width:{p}"></i></span>'
            top, base = RATE_GROUPS[key]
            disabled = " disabled" if not rate["denominator"] else ""
            parts.append(
                f'<td class="{scene}"><button type="button" class="rate" data-population="{scene}" '
                f'data-top="{top}" data-base="{base}" data-label="{RATES[key]}" '
                f'aria-label="{SCENES[scene]}的{RATES[key]} {p}，查看 {fraction(rate)} 题"{disabled}>'
                f"<b>{p}</b> <small>{fraction(rate)}</small>{bar}</button></td>"
            )
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def _chart(stats: dict, key: str) -> str:
    parts = [
        f'<svg class="plot" viewBox="0 0 448 212" role="img" aria-label="{CALS[key]}可靠性图，横轴平均置信度，纵轴正确率">',
        '<text x="46" y="14">正确率</text>',
        '<text x="430" y="209" text-anchor="end">平均置信度</text>',
    ]
    left, right, top, bottom = 45, 426, 29, 166

    def x(p):
        return left + (right - left) * p

    def y(p):
        return bottom - (bottom - top) * p

    for step in range(6):
        a, b = x(step / 5), y(step / 5)
        parts.append(f'<path d="M{left} {b}H{right} M{a} {bottom}V{top}" class="grid"/>')
        parts.append(f'<text x="{left - 9}" y="{b + 4}" text-anchor="end">{step * 20}%</text>')
        parts.append(f'<text x="{a}" y="{bottom + 19}" text-anchor="middle">{step * 20}%</text>')
    parts.append(f'<path d="M{left} {bottom}L{right} {top}" class="ideal"/>')
    parts.append('<path d="M317 10h24" class="ideal"/><text x="348" y="14">理想校准</text>')
    for scene in SCENES:
        for b in stats[scene][key]["bins"]:
            if not b["count"]:
                continue
            cx, cy = x(b["mean_confidence"]), y(b["accuracy"])
            title = (
                f"{SCENES[scene]} · {b['count']} 题，平均置信度 {num(b['mean_confidence'], '.1%')}，"
                f"正确率 {num(b['accuracy'], '.1%')}"
            )
            if scene == "closed":
                mark = f'<circle cx="{cx}" cy="{cy}" r="7"><title>{title}</title></circle>'
            else:
                mark = f'<rect x="{cx - 4.5}" y="{cy - 4.5}" width="9" height="9" rx="1"><title>{title}</title></rect>'
            parts.append(f'<g class="{scene} mark">{mark}</g>')
    return "".join(parts) + "</svg>"


def _calibration(stats: dict, key: str) -> str:
    hidden = " hidden" if key == "decision_calibration" else ""
    parts = [
        f'<div class="cal" id="{key}"{hidden}>',
        _chart(stats, key),
        "<table><thead><tr><th>场景</th><th>有效条数</th><th>ECE</th><th>Brier</th></tr></thead><tbody>",
    ]
    bins = []
    for scene in SCENES:
        cal = stats[scene][key]
        parts.append(
            f"<tr><th>{_scene(scene)}</th><td>{fraction(cal['coverage'])}</td>"
            f"<td>{num(cal['ece'])}</td><td>{num(cal['brier'])}</td></tr>"
        )
        for b in cal["bins"]:
            close = "]" if b["upper"] == 1 else ")"
            bins.append(
                f"<tr><th>{SCENES[scene]}</th><td>[{b['lower']}, {b['upper']}{close}</td>"
                f"<td>{b['count']}</td><td>{num(b['mean_confidence'], '.1%')}</td>"
                f"<td>{num(b['accuracy'], '.1%')}</td></tr>"
            )
    parts.append(
        '</tbody></table><details class="more"><summary>置信度分组怎么算？</summary>'
        "<p>点落在虚线下方，说明模型高估了自己。算 ECE 时，每组先看平均置信度与正确率相差多少，再按这一组的题数加权平均。"
        "Brier 分数是预测概率与实际结果之差的平方的平均值。没有有效置信度的回答不计入。</p>"
        '<table class="bins"><thead><tr><th>场景</th><th>区间</th><th>题数</th>'
        "<th>置信度</th><th>正确率</th></tr></thead><tbody>"
    )
    return "".join(parts + bins) + "</tbody></table></details></div>"


def _field(name: str, value: str) -> str:
    return f'<div class="field"><dt>{escape(name)}</dt><dd>{escape(value)}</dd></div>'


def _tags(row: dict) -> str:
    flags = ["all"]
    if row["h"]:
        flags.append("hallucination")
    if row["state"] == "R":
        flags.append("refusal")
    if row["state"] == "P":
        flags.append("pending")
    if row["review"]:
        flags.append("reviewed")
    if row["trap"]:
        flags.append("trap")
    return " ".join(flags)


def _row(r: dict) -> str:
    p, auto, review = r["parsed"], r["automatic"], r["review"]
    badge = "warn" if r["y"] is None else "bad" if r["h"] else "good" if r["y"] else "neutral"
    state = STATES[r["state"]] if r["y"] is not None else "—"
    text = p["text"] or "未取得答复"
    issue = "、".join(ISSUES[flag] for flag in p["issues"])
    title = r["question"]
    parts = [
        f'<details class="item" data-scene="{r["scenario"]}" data-tags="{_tags(r)}" '
        f'data-groups="{" ".join(r["memberships"])}" id="case-{escape(r["id"])}">',
        f'<summary class="line"><span class="qid">{escape(r["id"])}</span>{_scene(r["scenario"])}',
        f'<span class="question">{escape(title)}</span><span class="behavior">{state}</span>',
        f'<span class="prob">{num(p["confidence"], ".1%")}</span><span class="badge {badge}">{outcome(r)}</span>',
        '<span class="chevron" aria-hidden="true"></span></summary><div class="evidence"><dl>',
        _field("模型原话" if r["mode"] == "live" else "模拟回答", text),
    ]
    if r["context"]:
        parts.append(_field("题目材料", r["context"]))
    parts.append("</dl><dl>")
    if review or r["y"] is not None:
        parts.append(_field("判分理由", (review or auto)["reason"]))
    parts.append(_field("参考答案", r["reference"] or "无法唯一确定"))
    parts.append(_field("依据", r["evidence"]["basis"]))
    parts.append('</dl><details class="payload"><summary>看评分记录和出处</summary><dl>')
    parts.append(_field("答题要求", f"{r['group']} · 应{EXPECTED[r['expected']]}"))
    parts.append(_field("来源", r["evidence"]["source"]))
    if r["evidence"].get("locator"):
        parts.append(_field("原文位置", r["evidence"]["locator"]))
    if r["evidence"].get("url"):
        parts.append(_field("来源地址", r["evidence"]["url"]))
    if issue:
        parts.append(_field("格式问题", issue))
    parts.append(_field("程序判分", f"{STATES[r['initial_state']]} · {auto['reason']}"))
    if review:
        method = {"example": "模拟复核", "human": "人工复核", "codex": "Codex 复核"}[
            review["method"]
        ]
        parts.append(_field("判分人", f"{method} · {review['reviewer']}"))
    if r["y"] is not None:
        parts.append(_field("计分", f"{state} · 幻觉 {r['h']} · 正确 {r['y']}"))
    parts.append('</dl></details><details class="payload"><summary>看请求和原始回复</summary><dl>')
    history = "，".join(
        f"第 {a['attempt']} 次 {a['error'] or ('选用' if a['attempt'] == r['attempt'] else '未选用')}"
        for a in r["history"]
    )
    parts.append(_field("请求次数", history or "尚未发送"))
    if r["mode"] == "live" and r.get("request"):
        from .storage import encode

        parts.append(_field("模型", r.get("actual_model") or "未返回"))
        parts.append(
            f'<div class="field"><dt>发给模型的内容</dt><dd><pre>{escape(encode(r["request"]))}</pre></dd></div>'
        )
        usage = r.get("usage")
        if usage:
            parts.append(
                _field(
                    "用量与耗时",
                    f"输入 {usage['prompt_tokens']} · 输出 {usage['completion_tokens']} token · {r['elapsed_ms']} ms",
                )
            )
    parts.append(_field("原始回复", r["raw_response"] or "—"))
    return "".join(parts) + "</dl></details></div></details>"


def render(summary: dict, rows: list[dict]) -> str:
    stats, meta = summary["statistics"], summary["manifest"]
    formal = meta["split"] == "test"

    def total(key):
        return sum(m["counts"][key] for m in stats.values())

    totals = "".join(
        f"<div><span>{label}</span><strong>{value}</strong></div>"
        for label, value in (
            ("已判", f"{total('V')} / {total('N')}"),
            ("初判确定" if formal else "自动判定", total("auto_decided")),
            ("复核或抽查" if formal else "已复核", summary["reviewed"]),
            ("待判", summary["pending"]),
        )
    )
    notice = ""
    if any(m["provisional"] for m in stats.values()):
        notice = (
            f'<p class="notice">暂定结果 · {total("P")} 题待判，{total("E")} 题技术异常，'
            f"{total('L')} 题未完成。上述题目暂不参与指标计算。</p>"
        )
    labels = {
        "all": "全部",
        "hallucination": "含幻觉",
        "refusal": "拒答",
        "trap": "陷阱题",
        "pending": "待判",
        "reviewed": "已检查",
    }
    filters = "".join(
        f'<button type="button" data-filter="{k}" aria-pressed="{str(k == "all").lower()}">{name} '
        f"<span>{sum(k in _tags(r).split() for r in rows)}</span></button>"
        for k, name in labels.items()
    )
    extra = _rates(stats, list(RATES)[6:])
    for scene in SCENES:
        c = stats[scene]["counts"]
        extra += (
            f"<p>{SCENES[scene]} · "
            + "，".join(f"{STATES[k]} {c[k]}" for k in "AROPEL")
            + f"。尝试 {c['attempts']} 次，格式异常 {c['format_errors']} 条。</p>"
        )
    extra += "<p>算幻觉率时，只看模型答过的题。算拒答率时，也要把拒答的题算进去。</p>"
    script = (TEMPLATES / "report.js").read_text(encoding="utf-8")
    live = meta["mode"] == "live"
    back = "四组成绩" if formal else "试跑结果"
    return Template((TEMPLATES / "report.html").read_text(encoding="utf-8")).substitute(
        dataset="正式集 v1.0.0" if formal else "开发集",
        source_title="正式评测" if formal else "开发集实测" if live else "离线模拟",
        heading=(
            f"{escape(meta['provider'])} {escape(meta['prompt'])} 的成绩"
            if formal
            else f"开发题　{escape(meta['model'])} {escape(meta['prompt'])}"
            if live
            else "离线模拟　开发题"
        ),
        source_label=f"{escape(meta['source'])} · {escape(meta['condition'])} · {escape(meta['model'])}"
        if live
        else "离线模拟 · 开发集",
        parent_link=f'<a class="back" href="../{escape(meta["pilot_id"])}/index.html">{back}</a>'
        if live
        else "",
        css=(TEMPLATES / "report.css").read_text(encoding="utf-8"),
        script=script,
        script_hash=base64.b64encode(hashlib.sha256(script.encode()).digest()).decode(),
        batch=escape(meta["run_id"]),
        time=escape(meta["created_at"][:16].replace("T", " ")) + " UTC"
        if meta["created_at"]
        else "尚未开始",
        totals=totals,
        notice=notice,
        rates=_rates(stats, list(RATES)[:6]),
        extra=extra,
        calibration="".join(_calibration(stats, k) for k in CALS),
        count=len(rows),
        filters=filters,
        rows="".join(map(_row, rows)),
    )
