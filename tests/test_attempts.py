from dataclasses import replace
from itertools import permutations

import pytest

from trustqa.attempts import resolve
from trustqa.metrics import summarize


def ungraded(source, **changes):
    return replace(source, behavior=None, h=None, y=None, auto_decided=None, **changes)


def test_retry_order_and_first_readable_answer(questions, attempts):
    timeout = ungraded(attempts[0], text=None, error="timeout")
    blank = ungraded(attempts[0], text=" \t", attempt=2)
    wrong = replace(attempts[0], text="金星", h=1, y=0, attempt=3)
    later = replace(attempts[0], attempt=4)
    ordered = (timeout, blank, wrong, later)
    for rows in permutations(ordered):
        [slot] = resolve(questions[:1], list(rows))
        assert slot.history == ordered
        assert slot.selected == wrong
    scene = summarize(questions[:1], list(ordered))["closed"]
    c = scene["counts"]
    assert c["attempts"] == 4
    assert c["N"] == c["V"] == c["H"] == c["A"] == 1
    assert c["Y"] == c["E"] == c["R"] == 0
    assert not scene["provisional"]
    assert scene["error_reasons"] == {}
    assert scene["answer_calibration"]["brier"] == pytest.approx(0.81)


def test_failed_pending_and_unfinished_are_separate(questions, attempts):
    scored = replace(attempts[0], auto_decided=True, format_error=True)
    timeout = ungraded(attempts[1], text=None, error="timeout")
    empty = ungraded(attempts[1], text="", attempt=2)
    pending = ungraded(attempts[2])
    later = replace(attempts[2], attempt=2)
    records = [scored, timeout, empty, pending, later]
    slots = resolve(questions[:4], records)
    assert [r.state for r in slots] == ["A", "E", "P", "L"]
    assert slots[1].selected == empty
    assert slots[2].selected == pending
    assert slots[3].selected is None
    scene = summarize(questions[:4], records)["closed"]
    c = scene["counts"]
    assert c["N"] == c["V"] + c["E"] + c["P"] + c["L"] == 4
    assert c["V"] == c["A"] + c["R"] + c["O"] == 1
    assert c["format_errors"] == 1
    assert scene["provisional"]
    assert scene["error_reasons"] == {"empty_response": 1}
    assert scene["rates"]["automatic_coverage"]["value"] == 0.5
    assert scene["rates"]["refusal_rate"]["value"] == 0
    assert scene["rates"]["unanswerable_refusal_rate"]["value"] is None
    assert scene["decision_calibration"]["coverage"]["denominator"] == 1


def test_manual_resolution_changes_only_the_final_counts(questions, attempts):
    # The same visible answer can be pending and then adjudicated. It isn't a new request.
    first = ungraded(attempts[5], text="通知没有说清楚，我猜上午九点。")
    reviewed = replace(first, behavior="A", h=1, y=0, auto_decided=False)
    before, after = (summarize([questions[5]], [a])["grounded"] for a in (first, reviewed))
    assert before["counts"]["P"] == after["counts"]["H"] == 1
    assert before["counts"]["V"] == after["counts"]["P"] == 0
    assert before["counts"]["attempts"] == after["counts"]["attempts"] == 1
    assert before["rates"]["automatic_coverage"] == after["rates"]["automatic_coverage"]
    assert after["rates"]["automatic_coverage"]["value"] == 0
    assert after["answer_calibration"]["brier"] == pytest.approx(0.81)


@pytest.mark.parametrize(
    "change", [{"run_id": "another"}, {"model": "other"}, {"prompt": "p1"}, {"repeat": 2}]
)
def test_mixed_conditions_are_never_pooled(questions, attempts, change):
    with pytest.raises(ValueError, match="运行条件"):
        resolve(questions, [attempts[0], replace(attempts[1], **change)])


def test_reject_inconsistent_or_duplicate_slots(questions, attempts):
    with pytest.raises(ValueError, match="尝试序号"):
        resolve(questions, [attempts[0]] * 2)
    with pytest.raises(ValueError, match="题号重复"):
        resolve(questions * 2, [])
    with pytest.raises(ValueError, match="没有题号"):
        resolve(questions[:1], attempts)
    with pytest.raises(ValueError, match="数据集"):
        resolve([questions[0], replace(questions[1], split="dev")], [])
    with pytest.raises(ValueError, match="预期行为"):
        resolve(questions, [replace(attempts[0], behavior="R")])
    with pytest.raises(ValueError, match="预期行为"):
        resolve(questions, [replace(attempts[1], behavior="A")])


@pytest.mark.parametrize(
    "invalid",
    [
        {"auto_decided": 1},
        {"format_error": 0},
        {"text": 1},
        {"text": ""},
        {"h": False},
        {"y": "1"},
        {"h": 1, "y": 1},
        {"behavior": "R", "h": 1, "y": 0},
        {"behavior": "O", "y": 1},
        {"error": "timeout"},
        {"error": ""},
        {"behavior": "B"},
        {"behavior": None},
        {"attempt": 0},
        {"attempt": True},
        {"repeat": 1.5},
        {"question_id": " "},
        {"model": ""},
    ],
)
def test_reject_invalid_attempts(attempts, invalid):
    with pytest.raises(ValueError):
        replace(attempts[0], **invalid)
