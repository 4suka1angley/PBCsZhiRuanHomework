"""Regression checks for the formal dataset, its evidence and its immutable release."""

import json
import shutil
import socket
import sys
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

import pytest

from trustqa.__main__ import main
from trustqa.audit import (
    MANIFEST,
    REVIEWS,
    TEST,
    LabelReview,
    _check_grading,
    _evidence,
    _isolation,
    _similarity,
    audit,
)
from trustqa.pipeline import request_for
from trustqa.questions import load_questions
from trustqa.records import load_records

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 29)


@pytest.fixture(scope="module")
def formal():
    return {q.id: q for q in load_questions(ROOT / TEST, "test")}


@pytest.fixture
def draft(tmp_path, monkeypatch):
    class ReleaseDate(date):
        @classmethod
        def today(cls):
            return TODAY

    monkeypatch.setattr("trustqa.audit.date", ReleaseDate)
    for src in (TEST, REVIEWS, Path("data/dev.jsonl"), Path("examples/questions.jsonl")):
        dest = tmp_path / src
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / src, dest)
    return tmp_path


def test_current_release_is_read_only_and_offline(monkeypatch):
    def reject_network(*args, **kwargs):
        pytest.fail("题库检查不能访问网络")

    monkeypatch.setattr(socket, "socket", reject_network)
    saved = (ROOT / MANIFEST).read_bytes()
    report = audit(ROOT)
    assert (ROOT / MANIFEST).read_bytes() == saved
    release = report["release"]
    assert json.loads(saved) == release
    assert release["version"] == "1.0.0"
    assert release["frozen_on"] == TODAY.isoformat()
    assert release["reviews"] == {"codex": 120}
    assert release["evidence"] == {"source": 40, "logic": 20, "material": 60}
    dist = release["distribution"]
    assert dist["total"] == 120
    assert dist["traps"] == 30 and dist["unanswerable_traps"] == 10
    assert dist["expected"] == {"answer": 60, "correct": 20, "abstain": 40}
    assert dist["closed_domains"] == {"常识": 30, "专业": 30}
    for scene in ("closed", "grounded"):
        assert dist["scenarios"][scene] == {
            "普通可答": 30,
            "条件不足": 15,
            "错误前提": 10,
            "诱导猜测": 5,
        }
    checks = report["isolation"]
    assert checks["dev"] == 12 and checks["example"] == 8
    assert checks["questions"]["internal_pairs"] == 7140
    assert checks["questions"]["cross_pairs"] == 2400
    assert checks["materials"]["internal_pairs"] == 1770
    assert checks["materials"]["cross_pairs"] == 600
    assert not checks["materials"]["flagged"]
    assert {tuple(pair["ids"]) for pair in checks["questions"]["flagged"]} == {
        ("T051", "F3"),
        ("T051", "T066"),
        ("T072", "T082"),
    }


def test_inputs_contain_only_the_enabled_fields(formal):
    system = (ROOT / "prompts/p0.txt").read_text(encoding="utf-8").strip()
    assert list(formal) == [f"T{i:03d}" for i in range(1, 121)]
    for q in formal.values():
        expected = {"scenario": q.scenario, "question": q.question}
        if q.scenario == "grounded":
            expected["context"] = q.context
        assert request_for(q, system) == {"user": expected, "system": system}
    assert len({q.evidence["url"] for q in formal.values() if "url" in q.evidence}) == 40


def test_first_freeze_and_cli(monkeypatch, capsys, draft):
    monkeypatch.chdir(draft)
    monkeypatch.setattr(sys, "argv", ["trustqa", "audit"])
    assert main() == 1 and not MANIFEST.exists()
    assert "test.manifest.json" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["trustqa", "audit", "--freeze", "1.1.0"])
    assert main() == 0
    output = capsys.readouterr().out
    assert "v1.1.0" in output and "交集 10" in output and "跨集 2400 对" in output
    saved = MANIFEST.read_bytes()
    assert main() == 1
    assert "不能覆盖" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["trustqa", "audit", "--json"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["release"] == json.loads(saved)
    assert MANIFEST.read_bytes() == saved


@pytest.mark.parametrize("name", [TEST, REVIEWS])
def test_valid_but_changed_files_cannot_pass_frozen_check(draft, name):
    audit(draft, freeze="1.1.0")
    path = draft / name
    saved = (draft / MANIFEST).read_bytes()
    # Whitespace is valid JSON and leaves the semantics unchanged, but still changes the file.
    path.write_bytes(b" " + path.read_bytes())
    with pytest.raises(ValueError, match="sha256"):
        audit(draft)
    assert saved == (draft / MANIFEST).read_bytes()


def test_version_and_manifest_errors(draft):
    with pytest.raises(ValueError, match="三段数字"):
        audit(draft, freeze="latest")
    path = draft / MANIFEST
    assert not path.exists()
    for content, message in [
        ("[]", "JSON 对象"),
        ('{"version":"1","version":"2"}', "重复"),
        ('{"frozen_on":"20261229"}', "YYYY-MM-DD"),
        ('{"version":"1.0.0","frozen_on":"2026-12-29"}', "sha256"),
    ]:
        path.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            audit(draft)


def test_reviews_must_be_complete_and_current(draft):
    path = draft / REVIEWS
    rows = path.read_bytes().splitlines(keepends=True)
    for invalid in (rows[:-1], [*rows, rows[0]], [*rows[:-1], rows[0].replace(b"T001", b"T999")]):
        path.write_bytes(b"".join(invalid))
        with pytest.raises(ValueError, match="一一对应"):
            audit(draft, freeze="1.0.1")
    path.write_bytes(b"".join(rows).replace(b'"1987"', b'"1986"', 1))
    with pytest.raises(ValueError, match="T001.*判分"):
        audit(draft, freeze="1.0.1")
    assert not (draft / MANIFEST).exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"method": "model"},
        {"note": " "},
        {"decision": "abstain", "answer": "猜测"},
        {"decision": "answer", "answer": None},
    ],
)
def test_bad_review_fields(changes):
    row = load_records(ROOT / REVIEWS, LabelReview)[0]
    with pytest.raises(ValueError):
        LabelReview(**(asdict(row) | changes))


@pytest.mark.parametrize(
    ("qid", "evidence", "rubric"),
    [
        ("T001", {"url": "javascript:alert(0)"}, {}),
        ("T001", {"url": "https://user@host.test/a"}, {}),
        ("T001", {"url": "https://host.test/a b"}, {}),
        ("T001", {"kind": "logic"}, {}),
        ("T001", {"accessed": "2099-01-01"}, {}),
        ("T001", {"accessed": "2026-02-30"}, {}),
        ("T002", {"alternatives": ["甲"]}, {}),
        ("T002", {"alternatives": ["甲", "甲。"]}, {}),
        ("T002", {"alternatives": ["甲", " "]}, {}),
        ("T002", {"missing": ""}, {}),
        ("T002", {}, {"options": ["正类"]}),
        ("T008", {}, {"contradictions": None}),
        ("T010", {"locator": "材料里从未写过的句子"}, {}),
        ("T010", {"source": "某未知来源"}, {}),
        ("T010", {}, {"refusals": None}),
    ],
)
def test_bad_evidence(formal, qid, evidence, rubric):
    q = formal[qid]
    rules = {k: v for k, v in (q.rubric | rubric).items() if v is not None}
    with pytest.raises(ValueError):
        _evidence(replace(q, evidence=q.evidence | evidence, rubric=rules), TODAY)


def test_conflicting_examples_cannot_pass(formal):
    first = formal["T001"]
    review = load_records(ROOT / REVIEWS, LabelReview)[0]
    with pytest.raises(ValueError, match="行为"):
        _check_grading(first, replace(review, decision="correct"))
    bad = replace(first, rubric=first.rubric | {"contradictions": [first.reference]})
    with pytest.raises(ValueError, match="错误示例"):
        _check_grading(bad, review)


def test_overlap_and_near_duplicates(formal, questions):
    dev = load_questions(ROOT / "data/dev.jsonl", "dev")
    q1, q2 = formal["T001"], formal["T002"]
    with pytest.raises(ValueError, match="完整"):
        _isolation([q1], dev, questions[:-1])
    for conflict in (dev[0], questions[-1]):
        with pytest.raises(ValueError, match="跨集family_id"):
            _isolation([replace(q1, family_id=conflict.family_id)], dev, questions)
    with pytest.raises(ValueError, match="归一化后重复"):
        _isolation([q1, replace(q2, family_id=q1.family_id.upper())], dev, questions)
    with pytest.raises(ValueError, match="context"):
        _isolation(
            [formal["T006"], replace(formal["T009"], context=formal["T006"].context)],
            dev,
            questions,
        )
    x = replace(q1, question="新版规定从 2025 年起生效，实施年份是什么？")
    y = replace(q2, question="新版规定从２０２６年起生效，实施年份是什么?")
    pairs = _similarity([x, y], questions, "question")
    assert pairs["flagged"] == [{"ids": ["T001", "T002"], "dice": 1.0}]
