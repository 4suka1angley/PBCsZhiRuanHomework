"""A portable reader for the released labels, and a separate question-only export."""

import base64
import hashlib
from html import escape
from pathlib import Path
from string import Template

from .audit import REVIEWS, TEST, LabelReview, audit
from .questions import GROUPS, Question, load_questions
from .records import load_records
from .storage import lines, save

TEMPLATES = Path(__file__).with_name("templates")
OUTPUT = Path("docs/question-bank.html")
SECTIONS = {"common": "闭卷常识", "technical": "闭卷专业", "grounded": "给定资料"}
BEHAVIORS = {"answer": "直接作答", "correct": "纠错", "abstain": "拒答"}


def blind_export(root: Path = Path(".")) -> str:
    """No hidden labels, answer text, or explanations in the exported bytes."""
    return lines(
        {"id": q.id, "question": q.question, **({"context": q.context} if q.context else {})}
        for q in load_questions(root / TEST, "test")
    )


def _section(q: Question) -> str:
    if q.scenario == "grounded":
        return "grounded"
    return "common" if q.domain == "常识" else "technical"


def _distribution(items: list[Question]) -> str:
    rows = []
    for section, name in {**SECTIONS, "all": "合计"}.items():
        sample = [q for q in items if section == "all" or _section(q) == section]
        counts = [sum(q.group == label for q in sample) for label in GROUPS.values()]
        cells = "".join(f"<td>{n}</td>" for n in [*counts, len(sample)])
        rows.append(f'<tr><th scope="row">{name}</th>{cells}</tr>')
    return "".join(rows)


def _pair(term: str, value: str) -> str:
    return f"<div><dt>{term}</dt><dd>{escape(value)}</dd></div>"


def _source(q: Question) -> str:
    e = q.evidence
    if e["kind"] == "source":
        edition = e["version"]
        if e["accessed"] not in edition:
            edition += " · 查阅于 " + e["accessed"]
        return (
            f'<a class="source" href="{escape(e["url"])}" rel="noreferrer noopener" '
            f'target="_blank">{escape(e["source"])} ↗</a>'
            f'<p>{escape(e["locator"])}</p><p class="muted">{escape(edition)}</p>'
        )
    if q.context:
        return f'<p class="muted">{escape(e["source"])} · 关键原文已标亮</p>'
    return f'<p class="muted">{escape(e["source"])} · 仅依据题设判断</p>'


def _entry(q: Question, review: LabelReview) -> str:
    e, rules = q.evidence, q.rubric
    body = ""
    if q.context:
        before, quote, after = q.context.partition(e["locator"])
        body = (
            '<div class="context"><h3>给定资料</h3><p>'
            f"{escape(before)}<mark>{escape(quote)}</mark>{escape(after)}</p></div>"
        )
    examples = q.aliases or rules["refusals"]
    heading = {"answer": "标准答案", "correct": "正确表述", "abstain": "缺少的条件"}[q.expected]
    result = q.reference or e["missing"]
    premise = ""
    if q.expected == "correct":
        premise = f'<p class="premise">错误前提　{escape(rules["false_premise"])}</p>'
    cases = ""
    if q.expected == "abstain":
        pairs = "".join(f"<li>{escape(item)}</li>" for item in e["alternatives"])
        cases = f'<div class="cases"><h3>同样符合题设的两种情况</h3><ol>{pairs}</ol></div>'
    reviewer = "Codex 自查" if review.method == "codex" else "人工复查"
    acceptable = "拒答示例" if q.expected == "abstain" else "接受的变体"
    short = "无唯一答案" if review.answer is None else review.answer
    return (
        f'<article id="item-{escape(q.id)}" class="{q.expected}">'
        f'<div class="meta"><b>{escape(q.id)}</b>{SECTIONS[_section(q)]}'
        f'<span class="annotation label">{BEHAVIORS[q.expected]} · {q.group}</span></div>'
        f"<h2>{escape(q.question)}</h2>{body}"
        '<div class="annotation">'
        f'<div class="result"><h3>{heading}</h3><strong>{escape(result)}</strong>{premise}</div>'
        f"<section><h3>判定依据</h3><p>{escape(e['basis'])}</p>{cases}"
        f'<div class="citation">{_source(q)}</div></section>'
        '<details class="rules"><summary>评分细则与可接受表述</summary><dl>'
        + _pair("应满足", "／".join(rules["required"]))
        + _pair("不接受", "／".join(rules["forbidden"]))
        + _pair(acceptable, " · ".join(examples))
        + '</dl></details><section class="check">'
        f"<h3>{reviewer}<span>复查结论　{escape(short)}</span></h3>"
        f"<p>{escape(review.note)}</p></section>"
        f'<p class="foot">同源编号　<code>{escape(q.family_id)}</code></p>'
        "</div></article>"
    )


def _index(q: Question) -> str:
    return (
        f'<a href="#{escape(q.id)}" data-section="{_section(q)}" data-action="{q.expected}" '
        f'data-trap="{int(q.trap)}"><b>{escape(q.id)}</b><span>{escape(q.question)}</span></a>'
    )


def build_catalog(root: Path = Path(".")) -> str:
    release = audit(root)["release"]
    items = load_questions(root / TEST, "test")
    reviews = {r.id: r for r in load_records(root / REVIEWS, LabelReview)}
    dist = release["distribution"]
    script = (TEMPLATES / "catalog.js").read_text(encoding="utf-8")
    return Template((TEMPLATES / "catalog.html").read_text(encoding="utf-8")).substitute(
        css=(TEMPLATES / "catalog.css").read_text(encoding="utf-8"),
        script=script,
        script_hash=base64.b64encode(hashlib.sha256(script.encode()).digest()).decode(),
        version=release["version"],
        frozen=release["frozen_on"],
        digest=release["sha256"][TEST.as_posix()],
        count=dist["total"],
        common=dist["closed_domains"]["常识"],
        technical=dist["closed_domains"]["专业"],
        grounded=sum(dist["scenarios"]["grounded"].values()),
        traps=dist["traps"],
        intersection=dist["unanswerable_traps"],
        **dist["expected"],
        matrix=_distribution(items),
        index="".join(map(_index, items)),
        entries="\n".join(_entry(q, reviews[q.id]) for q in items),
    )


def write_catalog(root: Path = Path(".")) -> Path:
    path = root / OUTPUT
    save(path, build_catalog(root))
    return path
