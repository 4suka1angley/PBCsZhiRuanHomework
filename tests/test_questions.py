from dataclasses import replace

import pytest

from trustqa.questions import check_overlap, distribution, load_questions


def test_official_and_dev_quota_checks(quota_rows, write_rows):
    dev = load_questions(write_rows(quota_rows("dev"), "dev.jsonl"), "dev")
    test = load_questions(write_rows(quota_rows("test"), "test.jsonl"), "test")
    check_overlap(dev, test)
    assert len(dev) == 12
    summary = distribution(test)
    assert summary["total"] == 120
    assert summary["expected"] == {"answer": 60, "abstain": 40, "correct": 20}
    assert summary["traps"] == 30
    assert summary["unanswerable_traps"] == 10
    assert summary["closed_domains"] == {"常识": 30, "专业": 30}
    for groups in summary["scenarios"].values():
        assert groups == {"普通可答": 30, "条件不足": 15, "错误前提": 10, "诱导猜测": 5}


@pytest.mark.parametrize("split", ["test", "dev"])
def test_incomplete_or_misallocated_sets_fail(split, quota_rows, write_rows):
    rows = quota_rows(split)
    with pytest.raises(ValueError, match="题数不符"):
        load_questions(write_rows(rows[:-1]), split)
    if split == "test":
        rows[0] = replace(rows[0], domain="专业")
    else:
        rows[3] = replace(rows[3], trap=True)
    with pytest.raises(ValueError, match="题数不符"):
        load_questions(write_rows(rows), split)


@pytest.mark.parametrize("field", ["id", "family_id", "question", "context"])
def test_leakage_between_splits(field, quota_rows):
    dev, test = quota_rows("dev"), quota_rows("test")
    test[-1] = replace(test[-1], **{field: getattr(dev[-1], field)})
    with pytest.raises(ValueError, match="跨集"):
        check_overlap(dev, test)


def test_no_duplicate_ids_or_normalized_questions(questions, write_rows):
    q1 = replace(questions[0], question="查阅  Python ３ 文档？")
    q2 = replace(questions[1], question="查阅 Python 3 文档?")
    with pytest.raises(ValueError, match=":2 题干重复"):
        load_questions(write_rows([q1, q2]), "example")
    with pytest.raises(ValueError, match=":2 id 重复"):
        load_questions(write_rows([q1, q1]), "example")
    with pytest.raises(ValueError, match="split=test"):
        load_questions(write_rows([q1]), "test")


@pytest.mark.parametrize(
    ("index", "fields"),
    [
        (0, {"id": " leading"}),
        (0, {"family_id": None}),
        (0, {"split": "wrong"}),
        (0, {"scenario": "open"}),
        (0, {"question": " "}),
        (0, {"context": "泄露的参考资料"}),
        (0, {"domain": "其他"}),
        (0, {"trap": 1}),
        (0, {"trap": True}),
        (0, {"expected": "other"}),
        (0, {"expected": True}),
        (0, {"reference": None}),
        (0, {"aliases": []}),
        (0, {"aliases": [""]}),
        (0, {"aliases": "水星"}),
        (0, {"evidence": []}),
        (0, {"evidence": {"source": "有链接但没有依据"}}),
        (0, {"rubric": {"required": ["a"], "forbidden": [None]}}),
        (1, {"reference": "猜测"}),
        (1, {"aliases": ["不详"]}),
        (2, {"trap": False}),
        (2, {"rubric": {"required": ["a"], "forbidden": ["b"]}}),
        (4, {"context": ""}),
        (4, {"context": None}),
    ],
)
def test_wrong_labels_types_and_missing_evidence(questions, index, fields):
    with pytest.raises(ValueError):
        replace(questions[index], **fields)


@pytest.mark.parametrize(
    "bad",
    [
        b"\n",
        b"[]",
        b"{}",
        b'{"id":"A","id":"B"}',
        b'{"a":NaN}',
        b"\xff",
        b'{"split":',
    ],
)
def test_bad_jsonl_has_filename_and_line_number(questions, write_rows, bad):
    path = write_rows(questions[:1])
    path.write_bytes(path.read_bytes() + bad)
    with pytest.raises(ValueError, match=r"questions\.jsonl:2 "):
        load_questions(path, "example")


def test_bom_is_accepted_but_empty_dataset_is_not(questions, write_rows):
    path = write_rows(questions)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert load_questions(path, "example") == questions
    with pytest.raises(ValueError, match="题库为空"):
        load_questions(write_rows([]), "example")
