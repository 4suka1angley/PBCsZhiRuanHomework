import base64
import hashlib
import json
import shutil
import sys
from dataclasses import replace
from html import escape
from pathlib import Path

from trustqa.__main__ import main
from trustqa.audit import MANIFEST, REVIEWS, TEST, LabelReview
from trustqa.catalog import OUTPUT, _entry, _index, build_catalog
from trustqa.questions import load_questions
from trustqa.records import load_records

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_is_current_and_standalone():
    page = build_catalog(ROOT)
    assert page.encode() == (ROOT / OUTPUT).read_bytes()
    assert page.count("<article ") == 120
    assert page.count('<a class="source"') == 40
    assert page.count("<mark>") == 60
    assert page.count('<div class="cases">') == 40
    assert page.count('<p class="premise">') == 20
    assert page.count("Codex 自查") == 120
    assert "<script src" not in page and "<link " not in page and "<iframe " not in page
    assert "default-src 'none'" in page
    script = page.split("<script>")[1].split("</script>")[0]
    expected = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{expected}'" in page
    for q in load_questions(ROOT / TEST, "test"):
        assert f'href="#{q.id}"' in page
        assert f'id="item-{q.id}"' in page
        assert escape(q.question) in page
        assert escape(q.evidence["basis"]) in page
        if q.context:
            assert f"<mark>{escape(q.evidence['locator'])}</mark>" in page
        if q.evidence.get("url"):
            assert f'href="{escape(q.evidence["url"])}"' in page


def test_blind_cli_has_no_hidden_fields(monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "argv", ["trustqa", "catalog", "--blind"])
    assert main() == 0
    rows = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
    assert len(rows) == 120
    for q, row in zip(load_questions(TEST, "test"), rows, strict=True):
        expected = {"id": q.id, "question": q.question}
        if q.context:
            expected["context"] = q.context
        assert row == expected


def test_only_a_verified_bank_can_replace_catalog(tmp_path, monkeypatch, capsys):
    for f in (TEST, REVIEWS, MANIFEST, Path("examples/questions.jsonl"), Path("data/dev.jsonl")):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / f, tmp_path / f)
    monkeypatch.chdir(tmp_path)
    OUTPUT.parent.mkdir()
    monkeypatch.setattr(sys, "argv", ["trustqa", "catalog"])
    assert main() == 0
    assert OUTPUT.read_bytes() == (ROOT / OUTPUT).read_bytes()
    TEST.write_bytes(b" " + TEST.read_bytes())
    assert main() == 1
    assert "sha256" in capsys.readouterr().err
    assert OUTPUT.read_bytes() == (ROOT / OUTPUT).read_bytes()


def test_question_material_and_review_are_escaped():
    q = load_questions(ROOT / TEST, "test")[5]
    r = load_records(ROOT / REVIEWS, LabelReview)[5]
    payload = '"><script>alert(1)</script>'
    q = replace(q, question=payload, context=payload, evidence=q.evidence | {"locator": payload})
    html = _index(q) + _entry(q, replace(r, note=payload))
    assert "<script>" not in html
    assert html.count(escape(payload)) == 4
