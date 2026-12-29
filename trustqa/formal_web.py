"""A single-file test-set explorer. All untrusted text is encoded, never evaluated."""

import base64
import hashlib
import json
from html import escape
from string import Template

from .comparison import PAIRS
from .plan import CONDITIONS
from .reports import SCENES, outcome
from .webreport import TEMPLATES


def render(summary, questions, groups):
    plan = summary["pilot"]
    totals = summary["totals"]
    data = {"questions": [], "scenes": SCENES, "pairs": PAIRS, "summary": summary}
    for q in questions:
        replies = {}
        for code in CONDITIONS:
            r = groups[code][q.id]
            p = r["parsed"]
            replies[code] = {
                "text": p["text"],
                "action": p["action"],
                "p": float(p["confidence"]) if p["confidence"] is not None else None,
                "state": r["state"],
                "h": r["h"],
                "y": r["y"],
                "verdict": outcome({**r, "expected": q.expected}),
                "reason": r["reason"],
                "review": (r["review"] or {}).get("method"),
            }
        data["questions"].append(
            {
                "id": q.id,
                "question": q.question,
                "scene": q.scenario,
                "group": q.group,
                "context": q.context,
                "trap": q.trap,
                "reference": q.reference,
                "basis": q.evidence["basis"],
                "domain": q.domain,
                "expected": q.expected,
                "responses": replies,
            }
        )
    encoded = (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    script = (TEMPLATES / "experiment.js").read_text("utf-8")
    style = (TEMPLATES / "experiment.css").read_text("utf-8")
    links = "".join(
        f'<a href="../{escape(plan["conditions"][code]["run_id"])}/index.html">{code} 明细 ↗</a>'
        for code in CONDITIONS
    )
    review = summary["review"]
    complete = not (totals["E"] + totals["L"] + totals["P"] + review["remaining"])
    status = "全部判定完成" if complete else "部分结果 · 待核验"
    return Template((TEMPLATES / "experiment.html").read_text("utf-8")).substitute(
        script_hash=base64.b64encode(hashlib.sha256(script.encode()).digest()).decode(),
        data=encoded,
        script=script,
        css=style,
        batch=escape(plan["run_id"]),
        state=status,
        notice=""
        if complete
        else (
            f'<div class="notice">待判 {totals["P"]}，技术异常 {totals["E"]}，未完成 {totals["L"]}，'
            f"复核及抽查队列还剩 {review['remaining']} 条。未决题不参与正式对照。</div>"
        ),
        n=totals["V"],
        planned=plan["planned"],
        links=links,
        protocol=totals["protocol_ok"],
        requests=totals["requests"],
        tokens=f"{totals['total_tokens']:,}",
        cost=totals["peak_cny"],
        checks=totals["reviewed"],
    )
