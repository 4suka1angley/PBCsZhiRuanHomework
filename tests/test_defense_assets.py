"""Compare the submitted native tables and slides with the frozen test run, offline."""

import base64
import hashlib
import json
import posixpath
import re
from decimal import Decimal
from io import BytesIO
from itertools import product
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from analysis.defense_check import CODES, SCENES, calibration, load

PROJECT = Path(__file__).resolve().parents[1]
FILES = PROJECT / "defense"
DECK = FILES / "答辩演示.pptx"


def document(name):
    with ZipFile(FILES / (name + ".docx")) as archive:
        return ElementTree.fromstring(archive.read("word/document.xml"))


def rows(table):
    return [
        ["".join(cell.itertext()) for cell in row.findall("{*}tc")]
        for row in table.findall("{*}tr")[1:]
    ]


def slide_table(deck, page):
    slide = ElementTree.fromstring(deck.read(f"ppt/slides/slide{page}.xml"))
    return rows(slide.find(".//{*}tbl"))


def test_native_results_and_calibration_tables():
    qs, decisions = load()
    tables = document("课程报告").findall(".//{*}tbl")
    results, scores = rows(tables[4]), rows(tables[5])
    with ZipFile(DECK) as deck:
        ppt_results, ppt_scores = slide_table(deck, 11), slide_table(deck, 13)
    assert all(len(t) == 8 for t in (results, scores, ppt_results, ppt_scores))
    for i, (scene, code) in enumerate(product(SCENES, CODES)):
        group = [decisions[code, q] for q in qs if qs[q]["scenario"] == scene]
        answers = [d for d in group if d["behavior"] == "A"]
        a = len(answers)
        r = sum(d["behavior"] == "R" for d in group)
        assert len(group) == a + r == 60
        assert all(
            qs[d["question_id"]]["expected"] == "abstain" for d in group if d["behavior"] == "R"
        )
        h, y = sum(d["h"] for d in answers), sum(d["y"] for d in group)
        model = ("DeepSeek" if code[0] == "A" else "千问") + " P" + code[1]
        label = SCENES[scene]
        assert results[i] == [
            label,
            code,
            f"{h}/{a}",
            f"{h / a:.1%}",
            f"{a}/60",
            f"{r / 60:.1%}",
            f"{r}/20",
            f"{y}/60",
        ]
        assert ppt_results[i] == [label, model, f"{h}/{a}", f"{a}/60", f"{r}/60", f"{y}/60"]
        values = [str(a), *(f"{v:.4f}" for seq in [answers, group] for v in calibration(seq))]
        assert scores[i] == [label, code, *values]
        assert ppt_scores[i] == [label, model, *values]


def chart_cells(deck, name):
    directory, part = posixpath.split(name)
    rels = ElementTree.fromstring(deck.read(f"{directory}/_rels/{part}.rels"))
    (target,) = [r.get("Target") for r in rels if r.get("Type").endswith("/package")]
    path = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
    with ZipFile(BytesIO(deck.read(path))) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        return {
            c.get("r"): Decimal(c.findtext("{*}v"))
            for c in sheet.findall(".//{*}c")
            if c.get("t", "n") == "n" and c.findtext("{*}v")
        }


def test_native_charts_and_embedded_workbooks():
    qs, decisions = load()
    counts, confidence, accuracy = [], [], []
    for code in ("A0", "B0"):
        group = [decisions[code, q] for q in qs if qs[q]["scenario"] == "grounded"]
        answers = [d for d in group if d["behavior"] == "A"]
        assert all(d["p"] >= Decimal(".8") for d in answers)
        right = sum(d["y"] for d in answers)
        total = sum(d["y"] for d in group)
        counts.append([total, right, total - right])
        confidence.append(sum(d["p"] for d in answers) / len(answers))
        accuracy.append(Decimal(right) / len(answers))
    with ZipFile(DECK) as deck:
        assert len([k for k in deck.namelist() if k.endswith(".xlsx")]) == 2
        charts = sorted(k for k in deck.namelist() if re.search(r"/charts/chart\d+\.xml$", k))
        for name, expected in zip(charts, [counts, [confidence, accuracy]], strict=True):
            chart = ElementTree.fromstring(deck.read(name))
            cells = chart_cells(deck, name)
            for series, wanted in zip(chart.findall(".//{*}ser"), expected, strict=True):
                ref = series.findtext(".//{*}val//{*}f")
                col, start, end_col, stop = re.fullmatch(
                    r".+!\$([A-Z]+)\$(\d+):\$([A-Z]+)\$(\d+)", ref
                ).groups()
                assert col == end_col
                source = [cells[f"{col}{row}"] for row in range(int(start), int(stop) + 1)]
                values = [Decimal(p.text) for p in series.findall(".//{*}val//{*}pt/{*}v")]
                for actual, editable, value in zip(values, source, wanted, strict=True):
                    assert abs(actual - value) < Decimal("1e-12")
                    assert abs(editable - value) < Decimal("1e-12")


def test_same_talk_and_questions_in_all_practice_materials():
    index = (FILES / "index.html").read_text(encoding="utf8")
    # The page can look intact yet all its controls stop working after a text edit.
    for tag in ("style", "script"):
        (content,) = re.findall(f"<{tag}>(.*?)</{tag}>", index, re.DOTALL)
        digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in index
    guide = (PROJECT / "docs/defense.md").read_text(encoding="utf8")
    booklet = "".join(document("答辩手册").itertext())
    decoder = json.JSONDecoder()
    plan, _ = decoder.raw_decode(index.split("const plan=", 1)[1])
    groups, _ = decoder.raw_decode(index.split(",groups=", 1)[1])
    assert len(plan) == 10 and plan[0]["start"] == 0 and plan[-1]["end"] == 300
    assert all(a["end"] == b["start"] for a, b in zip(plan[:-1], plan[1:], strict=True))
    assert len({q for _, items in groups for q, _, _ in items}) == 40
    for _, items in groups:
        for question, answer, _ in items:
            assert question in guide and question in booklet
            assert answer in guide and answer in booklet
    with ZipFile(DECK) as deck:
        assert len([k for k in deck.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", k)]) == 15
        for n in range(1, 16):
            note = ElementTree.fromstring(deck.read(f"ppt/notesSlides/notesSlide{n}.xml"))
            text = "".join(note.itertext())
            assert "Notes" in text and "Sources" in text
            if n <= 10:
                line = plan[n - 1]["text"]
                assert line in text and line in guide and line in booklet
                cue = plan[n - 1]["how"]
                assert cue in text and cue in guide
                if n in (2, 4, 5, 7, 8, 9):
                    assert cue in booklet
