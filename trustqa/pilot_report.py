"""Report development instrumentation separately from any formal experiment."""

import csv
import io
import json
from collections import Counter
from decimal import Decimal
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template

from .grading import parse_response
from .plan import CONDITIONS, money, price
from .records import load_records
from .reports import SCENES, _cell, num, outcome
from .storage import save

STATES = {
    "finished": "采集结束",
    "paused": "已暂停",
    "blocked": "接口受阻",
    "interrupted": "中断",
    "ready": "尚未开始",
    "collecting": "采集中断",
    "request_limit": "已达请求上限",
    "budget_limit": "剩余额度不足",
    "usage_limit": "单次用量超限",
}


def _meter(plan: dict, rows: list[dict]) -> dict:
    """Meter all attempts, including failures with reported usage. Never impute missing usage."""
    reserved = unknown = peak = idle = Decimal(0)
    received = strict = with_usage = inputs = outputs = cached = cache_missing = 0
    errors, issues = Counter(), Counter()
    for row in rows:
        c = plan["conditions"][row["condition"]]
        reserved += Decimal(c["reserve_cny"])
        if row["error"]:
            errors[row["error"]] += 1
        else:
            received += 1
            parsed = parse_response(row["raw_response"])
            strict += not parsed.issues
            issues.update(parsed.issues)
        u = row["usage"]
        if not u:
            unknown += Decimal(c["reserve_cny"])
            continue
        with_usage += 1
        inputs += u["prompt_tokens"]
        outputs += u["completion_tokens"]
        cache_missing += u["cached_tokens"] is None
        cached += u["cached_tokens"] or 0
        fee = price(c["rates"], u["prompt_tokens"], u["completion_tokens"], u["cached_tokens"] or 0)
        peak += fee
        idle += fee / 2 if c["model"] == "deepseek-flash" else fee
    return {
        "requests": len(rows),
        "retries": sum(r["attempt"] > 1 for r in rows),
        "received": received,
        "protocol_ok": strict,
        "usage_count": with_usage,
        "prompt_tokens": inputs,
        "completion_tokens": outputs,
        "total_tokens": inputs + outputs,
        "cached_tokens": cached,
        "unknown_cache": cache_missing,
        "unknown_usage": len(rows) - with_usage,
        "idle_cny": money(idle),
        "peak_cny": money(peak),
        "reserve_cny": money(reserved),
        "unknown_reserve_cny": money(unknown),
        "errors": dict(errors),
        "issues": dict(issues),
    }


def _forecast(plan: dict, rows: list[dict], scenes: dict) -> list[dict]:
    """Project 60+60 per condition, without assuming cache hits, retries or a judge."""
    calculations = []
    idle = peak = guard = Decimal(0)
    for i, code in enumerate(CONDITIONS, 1):
        c = plan["conditions"][code]
        for scene in SCENES:
            sample = [
                r
                for r in rows
                if r["condition"] == code
                and not r["error"]
                and scenes[r["question_id"]] == scene
                and r["usage"]
            ]
            if len(sample) != 6:
                return calculations
            used = _meter(plan, sample)
            fee = price(c["rates"], used["prompt_tokens"] * 10, used["completion_tokens"] * 10)
            peak += fee
            idle += fee / 2 if c["model"] == "deepseek-flash" else fee
        guard += 120 * Decimal(c["reserve_cny"])
        calculations.append(
            {
                "conditions": list(CONDITIONS[:i]),
                "requests": 120 * i,
                "idle_cny": money(idle),
                "peak_cny": money(peak),
                "reserve_cny": money(guard),
            }
        )
    return calculations


def _csv(plan: dict, rows: list[dict], scenes: dict) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    fields = [
        "condition",
        "question_id",
        "attempt",
        "captured_at",
        "model",
        "actual_model",
        "finish_reason",
        "http_status",
        "error",
        "elapsed_ms",
    ]
    extra = ["prompt_tokens", "completion_tokens", "cached_tokens"]
    writer.writerow(["source", "scenario", *fields, *extra, "idle_cny", "peak_cny", "reserve_cny"])
    for r in rows:
        usage, cost = r["usage"], _meter(plan, [r])
        values = [
            plan["source"],
            scenes[r["question_id"]],
            *(r[k] for k in fields),
            *((usage or {}).get(k) for k in extra),
            cost["idle_cny"] if usage else None,
            cost["peak_cny"] if usage else None,
            cost["reserve_cny"],
        ]
        writer.writerow(map(_cell, values))
    return "\ufeff" + out.getvalue()


def summarize_pilot(
    report: Path, plan: dict, rows: list[dict], status: str, questions, results
) -> dict:
    scenes = {q.id: q.scenario for q in questions}
    conditions = {}
    totals = _meter(plan, rows)
    for code, result in results.items():
        subset = [r for r in rows if r["condition"] == code]
        stats = result["statistics"]
        groups = {}
        for scene in SCENES:
            trials = [r for r in subset if scenes[r["question_id"]] == scene]
            groups[scene] = {**_meter(plan, trials), "counts": stats[scene]["counts"]}
        conditions[code] = {
            **_meter(plan, subset),
            "scenes": groups,
            "models_returned": result["manifest"]["models_returned"],
            "fingerprints": sorted(
                {r["system_fingerprint"] for r in subset if r["system_fingerprint"]}
            ),
            "finish_reasons": dict(
                Counter(r["finish_reason"] for r in subset if r["finish_reason"])
            ),
            **{
                k: sum(g["counts"][k] for g in groups.values())
                for k in ("V", "P", "E", "L", "reviewed")
            },
        }
    for key in ("V", "P", "E", "L", "reviewed"):
        totals[key] = sum(v[key] for v in conditions.values())
    if sum(totals[k] for k in ("V", "P", "E", "L")) != plan["planned"]:
        raise ValueError("计划位置与分场景状态数不一致")
    summary = {
        "pilot": plan,
        "status": status,
        "totals": totals,
        "conditions": conditions,
        "first_request": rows[0]["captured_at"] if rows else None,
        "last_request": rows[-1]["captured_at"] if rows else None,
        "forecasts": _forecast(plan, rows, scenes) if plan["split"] == "dev" else [],
    }
    report.mkdir(parents=True, exist_ok=True)
    if plan["split"] == "test":
        from .experiment import publish

        save(report / "usage.csv", _csv(plan, rows, scenes))
        publish(report, summary, questions, results)
        return summary
    save(
        report / "summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
    )
    save(report / "usage.csv", _csv(plan, rows, scenes))
    md, html = _render(summary, questions)
    save(report / "report.md", md)
    save(report / "index.html", html)
    return summary


def _comparison(plan: dict, questions) -> str:
    """Read the same resolved answers as the four reports. Never infer scores from text."""
    lookup = {}
    for code, c in plan["conditions"].items():
        results = load_records(Path("runs") / c["run_id"] / "results.jsonl", dict)
        lookup[code] = {r["question_id"]: r for r in results}
    blocks = ['<section id="cases"><h2>同一道题，模型怎么答？</h2>']
    for q in questions:
        flags, cards = set(), []
        for code, c in plan["conditions"].items():
            r = lookup[code][q.id]
            verdict = outcome({**r, "expected": q.expected})
            flags.add(verdict)
            prob = num(r["parsed"]["confidence"], ".1%")
            url = f"../{c['run_id']}/index.html#case-{q.id}"
            warning = "warn" if r["h"] else ""
            body = r["parsed"]["text"] or "未取得可读答复"
            cards.append(
                f'<article class="{warning}"><div><a href="{escape(url)}">{code} ↗</a>'
                f"<strong>{verdict}</strong><span>置信度 {prob}</span></div><p>{escape(body)}</p></article>"
            )
        badge = "<em>含幻觉</em>" if "含幻觉" in flags else ""
        context = f"<p>材料　{escape(q.context)}</p>" if q.context else ""
        blocks.append(
            f'<details id="case-{escape(q.id)}"><summary><b>{escape(q.id)} · {SCENES[q.scenario]}</b>'
            f'{escape(q.question)}{badge}</summary>{context}<div class="grid">{"".join(cards)}</div>'
            f"<p>依据　{escape(q.evidence['basis'])}</p></details>"
        )
    return "".join(blocks) + "</section>"


def _render(summary: dict, questions) -> tuple[str, str]:
    plan, totals = summary["pilot"], summary["totals"]
    opts = plan["settings"]
    title = f"开发集试跑 · {plan['run_id']}"
    note = (
        f"{STATES[summary['status']]}，收到 {totals['received']}/{plan['planned']} 份答复，"
        f"其中 {totals['protocol_ok']} 份符合输出协议。有效 {totals['V']}，待复核 {totals['P']}，"
        f"技术异常 {totals['E']}，未开始 {totals['L']}。"
    )
    audit = (
        f"共尝试 {totals['requests']} 次，含 {totals['retries']} 次重试。"
        f"输入 {totals['prompt_tokens']:,}，输出 {totals['completion_tokens']:,}，"
        f"已报告缓存命中 {totals['cached_tokens']:,} token。"
        f"有 {totals['unknown_cache']} 次用量未注明缓存，按未命中计算。"
        f"另有 {totals['unknown_usage']} 次用量未知，单独预留 {totals['unknown_reserve_cny']} 元。"
        f"已知用量估算 {totals['idle_cny']} 至 {totals['peak_cny']} 元，以平台账单为准。"
    )
    md = [f"# {title}", plan["source"] + "。每个条件共 12 道开发题，仅用于验证接口和用量。", note]
    body = []

    def block(name, head, records, info, links=False):
        md.extend(["## " + name, info, "| " + " | ".join(head) + " |\n|" + "---|" * len(head)])
        display = {
            "运行条件": "四组成绩",
            "按场景核对用量": "模型用量",
            "正式实验费用预估": "正式实验预计花多少钱？",
            "费用口径": "怎么算费用？",
        }
        body.append(f"<section><h2>{escape(display.get(name, name))}</h2>")
        if info:
            body.append(f"<details><summary>统计说明</summary><p>{escape(info)}</p></details>")
        if not records:
            md.pop()
            body.append("</section>")
            return
        body.append(
            '<div class="scroll"><table><thead><tr>'
            + "".join(f'<th scope="col">{escape(h)}</th>' for h in head)
            + "</tr></thead><tbody>"
        )
        for record in records:
            cells = [str(x) for x in record]
            rendered = list(map(escape, cells))
            if links:
                url = "../" + plan["conditions"][cells[0]]["run_id"] + "/index.html"
                rendered[0] = f'<a href="{escape(url)}">{rendered[0]} ↗</a>'
                cells[0] = f"[{cells[0]}]({url})"
            md[-1] += "\n| " + " | ".join(cells) + " |"
            body.append(
                "<tr>"
                + "".join(
                    f'<td data-label="{escape(label)}">{c}</td>'
                    for label, c in zip(head, rendered, strict=True)
                )
                + "</tr>"
            )
        body.append("</tbody></table></div></section>")

    overview, groups = [], []
    for code, measured in summary["conditions"].items():
        c = plan["conditions"][code]
        overview.append(
            [
                code,
                c["model"],
                c["prompt"],
                " / ".join(measured["models_returned"]) or "—",
                measured["received"],
                measured["protocol_ok"],
                measured["reviewed"],
                measured["P"],
            ]
        )
        for scene, m in measured["scenes"].items():
            groups.append(
                [
                    code,
                    SCENES[scene],
                    m["requests"],
                    m["usage_count"],
                    m["prompt_tokens"],
                    m["completion_tokens"],
                    m["cached_tokens"],
                    m["peak_cny"],
                ]
            )
    block(
        "运行条件",
        ["报告", "请求模型", "提示", "返回标识", "答复", "合规", "已复核", "待复核"],
        overview,
        "点击条件编号查看分场景指标、实际请求、原始答复与判分证据。合规只检查 JSON 的行为、正文和置信度字段，答对与否另行判定。",
        True,
    )
    body.append(_comparison(plan, questions))
    block(
        "按场景核对用量",
        ["条件", "场景", "尝试", "有用量", "输入", "输出", "缓存命中", "高峰估算 / 元"],
        groups,
        audit,
    )
    projections = [
        [" + ".join(f["conditions"]), f["requests"], f["idle_cny"], f["peak_cny"], f["reserve_cny"]]
        for f in summary["forecasts"]
    ]
    block(
        "正式实验费用预估",
        ["累积条件", "计划请求", "闲时 / 元", "高峰 / 元", "保守预留 / 元"],
        projections,
        "按每组闭卷与资料各 6 题的用量分别推算至各 60 题，假设缓存不命中。实际长度可能变化。仅展示有完整用量的组合，不含重试和额外裁判。正式题未发送。",
    )
    prices = []
    for code in ("A0", "B0"):
        c = plan["conditions"][code]
        rates = c["rates"]
        prices.append(
            [c["model"], rates["input"], rates["cached"], rates["output"], c["reserve_cny"]]
        )
    block(
        "费用口径",
        ["模型", "输入", "命中缓存", "输出", "单次预留 / 元"],
        prices,
        f"单价按 {plan['prices_as_of']} 查阅的每百万 token 人民币计。DeepSeek 表中为高峰价，闲时按一半估算。千问两个时段均按表中单价估算。"
        f"每次按 {plan['input_allowance']} 输入和 {opts['max_output_tokens']} 输出预留。开发试跑总上限 {opts['budget_cny']} 元，"
        f"最多 {opts['max_requests']} 次，本批次已累计预留 {totals['reserve_cny']} 元。",
    )
    md.append("[逐次用量](usage.csv) · [结构化汇总](summary.json)")
    template = files("trustqa").joinpath("templates/pilot.html").read_text("utf-8")
    html = Template(template).substitute(
        title=escape(title),
        note=(
            f"两款模型各用两版提示词，收到 {totals['received']} 条回答，已判完 {totals['V']} 条。"
            if totals["received"] == totals["V"] == plan["planned"]
            else escape(note)
        ),
        batch=escape(plan["run_id"]),
        source=escape(plan["source"]),
        body="\n".join(body),
        date=escape((summary["first_request"] or "尚无请求")[:10]),
        cost=totals["peak_cny"],
        tokens=f"{totals['total_tokens']:,}",
        protocol=totals["protocol_ok"],
        planned=plan["planned"],
        attempts=totals["requests"],
        reviewed=totals["reviewed"],
    )
    return "\n\n".join(md) + "\n", html
