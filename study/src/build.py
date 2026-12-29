"""从已发布的逐题数据生成单文件自学课。请在项目根目录运行 python -m study.src.build。"""

import base64
import csv
import hashlib
import html
import json
import re
from decimal import Decimal as D
from pathlib import Path

from lxml import html as dom
from markdown_it import MarkdownIt

from analysis.defense_check import BATCH, CODES, calibration, load

base = Path(__file__).resolve().parent
root = base.parents[1]

out = root / "study"
questions, dec = load()
arch = root / "evidence" / BATCH
prompts = [(arch / (c + ".txt")).read_text("utf8").strip() for c in ["P0", "P1"]]
saved = json.loads((arch / "checkpoint.json").read_text("utf8"))["rows"]
checks = {(z["condition"], z["question_id"]): z for z in saved}
data = {}
tot = 0
for qid, q in questions.items():
    e = q["evidence"]
    data[qid] = dict(
        id=qid,
        scene=q["scenario"],
        question=q["question"],
        context=q["context"],
        type=q["expected"],
        trap=q["trap"],
        basis=e["basis"],
        alts=e.get("alternatives", []),
        missing=e.get("missing", ""),
        reference=q["reference"],
        source=e["source"],
        need=q["rubric"]["required"],
        answers={},
    )
for code in CODES:
    for line in (
        (root / "runs" / (BATCH + "-" + code) / "results.jsonl").read_text("utf8").splitlines()
    ):
        r = json.loads(line)
        qid = r["question_id"]
        q = questions[qid]
        d = dec[code, qid]
        saved = checks[code, qid]
        user = {
            k: q[k]
            for k in (
                ["scenario", "question", "context"] if q["context"] else ["scenario", "question"]
            )
        }
        sysmsg, usrmsg = saved["request"]["messages"]
        assert sysmsg["content"] == prompts[int(code[1])] and json.loads(usrmsg["content"]) == user
        assert saved["request"] == r["request"] and saved["raw_response"] == r["raw_response"]
        assert r["review"]["fingerprint"] == d["fingerprint"]
        assert (r["state"], r["h"], r["y"], r["reason"]) == (
            d["behavior"],
            d["h"],
            d["y"],
            d["reason"],
        )
        assert r["mode"] == "live" and r["attempt"] == 1
        assert r["parsed"]["text"] == json.loads(r["raw_response"])["text"]
        assert r["state"] in ("A", "R") and D(str(r["parsed"]["confidence"])) == d["p"]
        assert (d["p"] * 100) % 1 == 0
        data[qid]["answers"][code] = dict(
            text=r["parsed"]["text"],
            state=d["behavior"],
            h=d["h"],
            y=d["y"],
            why=d["reason"],
            initial=r["initial_state"],
            auto=r["automatic"]["reason"],
            p=int(d["p"] * 100),
            act=d["action"],
        )
        tot += r["initial_state"] != "P"
assert (
    tot == 172 and len(data) == 120 and set(map(lambda q: len(q["answers"]), data.values())) == {4}
)
metrics = list(
    csv.DictReader((root / "reports" / BATCH / "metrics.csv").read_text("utf-8-sig").splitlines())
)
table = []
for record in metrics:
    c = record["condition"]
    sc = record["scenario"]
    lab = "闭卷" if sc == "closed" else "资料"
    rows = [dec[c, id] for id, q in questions.items() if q["scenario"] == sc]
    sub = [d for d in rows if d["behavior"] == "A"]
    h = sum(d["h"] for d in rows)
    y = sum(d["y"] for d in rows)
    assert [len(rows), len(sub), 60 - len(sub), h, y] == [
        int(record[k]) for k in ("V", "A", "R", "H", "Y")
    ]
    e, b = calibration(sub)
    assert abs(e - D(record["answer_ece"])) < D("1e-12") and abs(b - D(record["answer_brier"])) < D(
        "1e-12"
    )
    table.append(
        f"| {lab} | {c} | {h}/{len(sub)} | {60 - len(sub)}/60 | {y}/60 | {e:.4f} | {b:.4f} |"
    )
assert len(table) == 8
book = (base / "lesson.md").read_text("utf8").replace("@@METRICS@@", "\n".join(table))
md = MarkdownIt("commonmark", {"html": False}).enable("table")
nav = []
chapters = []
shortnames = [
    "作业目标",
    "题库与标注",
    "实施六步",
    "四组如何对照",
    "自己当阅卷人",
    "还原幻觉与拒答",
    "置信度校准",
    "模型差距",
    "提示词实验",
    "自动化与偏差",
    "从题目追到源码",
    "五分钟现场",
    "答辩追问",
    "证据与分工",
    "闭卷验收",
]
esc = html.escape
sections = book.split("\n===\n")
assert len(sections) == len(shortnames)
for i, s in enumerate(sections, 1):
    title, kind, body = s.split("\n", 2)
    core, qa = body.rsplit("\n! ", 1)
    title = title[2:]
    kind = kind[2:]
    heading, answer = qa.split("\n", 1)
    answer, src = answer.rsplit("\n% ", 1)
    core = (
        md.render(core)
        .replace("<table>", '<div class="swipe"><table>')
        .replace("</table>", "</table></div>")
        .replace("<pre>", '<pre tabindex="0">')
    )
    if i == 15:
        head = "<h2>核对答案</h2>"
        a, b = core.split(head)
        core = (
            a
            + '<details class="endanswers"><summary>做完后核对答案</summary>'
            + b
            + '</details><div class="paper">'
            + head
            + b
            + "</div>"
        )
    tools = {
        1: [("judge-T031-B0", "亲手判一次 T031")],
        2: [("judge-T093-A0", "找标本编号的陷阱")],
        4: [("judge-T031-B1", "查这条回复的三个字段")],
        5: [("judge-T046-B0", "试判公式题")],
        6: [("score-grounded-A1", "试把 T109 改判"), ("judge-T109-A1", "查幼苗题原话")],
        7: [("score-grounded-B0", "自己算两种 ECE")],
        8: [("score-grounded-A0", "对照四组数据")],
        9: [("judge-T076-A1", "看最短路四份原文")],
        10: [("judge-T096-A1", "挑战边界题")],
        11: [("judge-T031-B0", "核查题面和初判")],
        12: [("oral-0", "模拟老师打断")],
        13: [("judge-T116-B0", "为什么 27 + 29 ≠ 57")],
        14: [("oral-7", "练习说明个人贡献")],
        15: [("judge-random", "随机抽一条真实答复"), ("oral-0", "开始口试")],
    }
    practice = "".join(
        f'<a class="btn soft" href="#{a}">{label} ↗</a>' for a, label in tools.get(i, [])
    )
    tag = "读完后口述" if i != 15 else "收尾"
    links = f'<div class="jump screen">{practice}</div>' if practice else ""
    footer = f"<footer><span>{esc(src)}</span><b>{i:02d} / 15</b></footer>"
    chapters.append(f'''<article class="lesson c{i}" id="lesson-{i}">
    <div class="topic"><span>第 {i:02d} 讲　{esc(kind)}</span><span class="paper">TrustQA　智能软件概论　·　答辩自学课</span></div>
    <h1>{esc(title)}</h1>{core}
    <aside class="speak"><h3>{esc(heading)}</h3>{md.render(answer)}</aside>
    {links}{footer}<div class="micro screen" data-unit="{i}"></div></article>''')
    nav.append(f'<a href="#lesson-{i}"><span>{i:02d}</span>{shortnames[i - 1]}</a>')


def read(n):
    p = base / n
    return p.read_text("utf8").strip() if p.exists() else ""


style = read("style.css")
script = read("course.js")


def json_safe(o):
    return (
        json.dumps(o, ensure_ascii=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )


def digest(s):
    return base64.b64encode(hashlib.sha256(s.encode("utf8")).digest()).decode()


tpl = read("template.html")
if not tpl:
    tpl = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>__STYLES__</style><main>__CHAPTERS__</main></html>'
blob = {"db": data, "prompts": prompts, "titles": shortnames}
for key in ["challenges", "quiz"]:
    if read(key + ".json"):
        blob[key] = json.loads(read(key + ".json"))
if "quiz" in blob:
    assert len(blob["quiz"]) == 15
results = (
    tpl.replace("__CHAPTERS__", "\n".join(chapters))
    .replace("__MENU__", "".join(nav))
    .replace("__STYLES__", style)
    .replace("__SCRIPT__", script)
    .replace("__DATA__", json_safe(blob))
    .replace("__CSS_DIGEST__", digest(style))
    .replace("__SCRIPT_DIGEST__", digest(script))
)
assert not re.search(
    r"sk-[A-Za-z0-9_.-]{16,}|APIs\.txt|[A-Z]:[\\/]Users[\\/]|<script [^>]*src=", results
)
path = out / "从零到答辩.html"
path.write_bytes(results.encode("utf8"))
ht = dom.fromstring(results)
assert len(ht.xpath("//article")) == 15
assert len(ht.xpath("//@id")) == len(set(ht.xpath("//@id")))
print(path, len(results.encode("utf8")), "bytes", tot, "auto-graded", len(dec), "real answers")
