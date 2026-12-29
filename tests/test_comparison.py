"""The population of each comparison must stay visible even with missing answers."""

from types import SimpleNamespace

import pytest

from trustqa.blind import sample_ids
from trustqa.comparison import compare, diagnostics, paired
from trustqa.plan import CONDITIONS


def item(i, expected="answer"):
    return SimpleNamespace(
        id=str(i),
        scenario="closed",
        expected=expected,
        split="test",
        group="普通可答",
        domain="专业",
        trap=False,
    )


def row(state="A", h=0, y=1, p=0.9, action="answer"):
    return dict(
        state=state,
        h=h,
        y=y,
        parsed={"confidence": p, "action": action},
        question_id="",
        initial_state=state,
    )


def test_only_common_valid_same_questions_enter_pairing():
    qs = [
        item(1),
        item(2, "abstain"),
        item(3, "correct"),
        item(4, "abstain"),
        item(5),
        item(6),
        item(7),
        item(8),
        item(9),
    ]
    a = {
        "1": row(h=1, y=0),
        "2": row(h=1, y=0),
        "3": row(),
        "4": row("R"),
        "5": row("O", y=0),
        "6": row(p=True),
        "7": row("P"),
        "8": row("E"),
    }
    b = {
        "1": row(p=0.8),
        "2": row("R"),
        "3": row("R", y=0),
        "4": row(h=1, y=0),
        "5": row("O", y=0, p=None),
        "6": row(h=1, y=0),
        "7": row(),
        "8": row("P"),
        "9": row(),
    }
    p = paired(qs, a, b)
    assert (p["planned"], p["common_valid"]) == (9, 6)
    assert p["excluded"] == [
        {"question_id": i, "left": x, "right": y}
        for i, x, y in [("7", "P", "A"), ("8", "E", "P"), ("9", "L", "A")]
    ]
    assert p["changes"]["improved"] == ["1", "2"]
    assert p["changes"]["regressed"] == ["3", "4", "6"]
    assert p["changes"]["new_refusal"] == ["2", "3"]
    assert p["changes"]["new_over_refusal"] == ["3"]
    assert p["changes"]["refusal_to_hallucination"] == ["4"]
    assert p["changes"]["hallucination_to_refusal"] == ["2"]
    assert p["delta"]["accuracy"] == pytest.approx(-1 / 6)
    assert p["delta"]["over_refusal_rate"] == 0.25
    assert p["left"]["R"] == 1 and p["right"]["R"] == 2
    assert p["left"]["hallucination_rate"]["value"] == 0.5
    both = p["both_answered"]
    assert both["ids"] == ["1", "6"] and both["resolved"] == ["1"] and both["introduced"] == ["6"]
    assert both["left"]["denominator"] == both["right"]["denominator"] == 2
    assert p["answer_calibration"]["matched"] == 1
    assert p["answer_calibration"]["missing"] == ["6"]
    assert p["answer_calibration"]["left"]["ece"] == 0.9
    assert p["answer_calibration"]["right"]["ece"] == 0.2
    assert p["decision_calibration"]["matched"] == 4
    assert p["decision_calibration"]["missing"] == ["5", "6"]
    reverse = paired(qs, b, a)
    assert reverse["changes"]["removed_over_refusal"] == ["3"]
    assert reverse["delta"]["accuracy"] == pytest.approx(1 / 6)


def test_empty_and_all_refusal_are_not_zero_hallucination():
    qs = [item(1, "abstain")]
    left = {"1": row("R")}
    pair = paired(qs, left, left)
    assert pair["left"]["refusal_rate"]["value"] == 1
    assert pair["left"]["over_refusal_rate"]["value"] is None
    assert pair["delta"]["hallucination_rate"] is None
    assert pair["both_answered"]["left"]["value"] is None
    assert pair["answer_calibration"]["left"]["brier"] is None
    assert pair["decision_calibration"]["right"]["ece"] == 0.1
    absent = paired(qs, {}, left)
    assert absent["common_valid"] == 0 and absent["left"]["accuracy"]["value"] is None
    assert absent["delta"]["accuracy"] is None


def test_diagnostic_population_requires_all_four_groups():
    qs = [item(1), item(2, "abstain")]
    group = {c: {"1": row(), "2": row("R", action="abstain")} for c in CONDITIONS}
    group["A0"]["1"] = row(h=1, y=0, p=0.9, action="abstain")
    group["B0"]["2"] = row("P", y=None)
    group["A1"]["2"] = row(h=1, y=0, p=0.899)
    for g in group.values():
        for k, r in g.items():
            r["question_id"] = k
    d = diagnostics(qs, group)
    assert d["closed"]["common"] == ["1"]
    assert d["closed"]["effects"] == {"A": {"Y": 1, "H": -1, "R": 0}, "B": {"Y": 0, "H": 0, "R": 0}}
    assert d["grounded"]["effects"]["B"]["Y"] is None
    cells = d["closed"]["details"]
    assert cells["A0"]["refusal_conflicts"] == cells["A0"]["high_errors"] == ["1"]
    assert cells["A1"]["high_n"] == 1 and cells["A1"]["high_errors"] == []
    assert cells["B0"]["action_n"] == 1
    pairs, strata = compare(qs, group)
    assert pairs["A0-A1"]["closed"]["common_valid"] == 2
    assert strata["closed"]["专业"]["B0"]["V"] == 1
    assert strata["closed"]["全部陷阱"]["A0"]["accuracy"]["value"] is None
    with pytest.raises(ValueError, match="四组"):
        compare(qs, {"A0": group["A0"]})
    qs[0].split = "dev"
    with pytest.raises(ValueError, match="四组"):
        compare(qs, group)


def test_check_sample_is_stable_and_covers_small_strata():
    qs = [item(i) for i in range(41)] + [item(41, "correct"), item(42, "abstain")]
    g = {q.id: row() for q in qs}
    g["40"] = row("P")
    g["42"] = row("R")
    g["41"]["state"] = "P"  # later status cannot change the sample
    ids = sample_ids(qs, g, 20261229, "A1", "closed")
    assert len(ids) == 5 and {"41", "42"} <= set(ids) and "40" not in ids
    assert ids == sample_ids(qs[::-1], g, 20261229, "A1", "closed")
    assert ids != sample_ids(qs, g, 9, "A1", "closed")
    assert sample_ids(qs, g, 9, "A1", "grounded") == []
    assert sample_ids(qs[-2:], g, 9, "A1", "closed") == ["41", "42"]
