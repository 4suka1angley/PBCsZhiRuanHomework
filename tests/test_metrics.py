import json
import math
from dataclasses import replace
from fractions import Fraction
from random import Random

import pytest

from trustqa.metrics import calibration, summarize
from trustqa.records import load_records


def assert_rate(rate, numerator, denominator):
    value = numerator / denominator if denominator else None
    assert rate == {"numerator": numerator, "denominator": denominator, "value": value}


def test_hand_calculated_examples(questions, attempts):
    # Expected results are derived by hand in docs/scoring.md, section 5.
    results = summarize(questions, attempts)
    assert set(results) == {"closed", "grounded"}
    expected = {
        "closed": {
            "counts": (4, 3, 1, 1, 3, 0, 1),
            "answer_calibration": (2 / 15, 0.46 / 3),
            "decision_calibration": (0.15, 0.125),
        },
        "grounded": {
            "counts": (4, 2, 2, 2, 1, 1, 0),
            "answer_calibration": (0.95, 0.905),
            "decision_calibration": (0.75, 0.635),
        },
    }
    for scene, row in expected.items():
        actual = results[scene]
        c = actual["counts"]
        assert (
            tuple(c[k] for k in ("V", "A", "R", "H", "Y", "R_S", "correction_success"))
            == row["counts"]
        )
        assert c["N"] == c["V"] + c["E"] + c["P"] + c["L"] == 4
        assert c["V"] == c["A"] + c["R"] + c["O"] == c["S"] + c["U"]
        assert c["H"] <= c["A"]
        rates = actual["rates"]
        assert_rate(rates["hallucination_rate"], c["H"], c["A"])
        assert_rate(rates["hallucination_per_valid"], c["H"], 4)
        assert_rate(rates["refusal_rate"], c["R"], 4)
        assert_rate(rates["unanswerable_refusal_rate"], 1, 2)
        assert_rate(rates["over_refusal_rate"], c["R_S"], 2)
        assert_rate(rates["valid_coverage"], 4, 4)
        assert_rate(rates["answer_coverage"], c["A"], 4)
        assert_rate(rates["accuracy"], c["Y"], 4)
        assert_rate(rates["correction_rate"], c["correction_success"], 1)
        assert_rate(rates["automatic_coverage"], 0, 4)
        for key, n in (("answer_calibration", c["A"]), ("decision_calibration", 4)):
            cal = actual[key]
            assert_rate(cal["coverage"], n, n)
            assert (cal["ece"], cal["brier"]) == pytest.approx(row[key])
    bins = results["closed"]["answer_calibration"]["bins"]
    assert [b["count"] for b in bins] == [0, 0, 0, 2, 1]
    assert bins[3]["mean_confidence"] == pytest.approx(0.65)
    assert bins[3]["accuracy"] == 0.5
    assert all(b["accuracy"] is b["mean_confidence"] is None for b in bins[:3])


def test_bin_edges_and_immediate_neighbors():
    edges = (0.2, 0.4, 0.6, 0.8)
    values = [0, *edges, 1]
    bins = calibration((p, 1) for p in values)["bins"]
    assert [b["count"] for b in bins] == [1, 1, 1, 1, 2]
    assert [b["lower"] for b in bins] == [0, *edges]
    assert [b["upper"] for b in bins] == [*edges, 1]
    below = calibration((math.nextafter(p, 0), 0) for p in edges)
    assert [b["count"] for b in below["bins"]] == [1, 1, 1, 1, 0]


def test_preserve_decimal_boundaries_in_jsonl(tmp_path):
    path = tmp_path / "probs.jsonl"
    values = [
        "0.19999999999999999999",
        "0.20000000000000000001",
        "1.00000000000000000001",
        "-1e-500",
    ]
    path.write_text("".join('{"p":' + p + "}\n" for p in values), encoding="utf-8")
    cal = calibration((row["p"], 1) for row in load_records(path, dict))
    assert [b["count"] for b in cal["bins"]] == [1, 1, 0, 0, 0]
    assert cal["missing_or_invalid"] == 2


def test_calibration_against_independent_fraction_arithmetic():
    rng = Random(20261216)
    for _ in range(100):
        n = rng.randint(1, 120)
        samples = [(Fraction(rng.randint(0, 100), 100), rng.getrandbits(1)) for _ in range(n)]
        groups = [[] for _ in range(5)]
        for p, y in samples:
            groups[min(4, int(p * 5))].append((p, y))
        ece = (
            sum(
                abs(sum(p for p, _ in g) / len(g) - Fraction(sum(y for _, y in g), len(g))) * len(g)
                for g in groups
                if g
            )
            / n
        )
        brier = sum((p - y) ** 2 for p, y in samples) / n
        result = calibration((float(p), y) for p, y in samples)
        assert result["ece"] == pytest.approx(float(ece), abs=1e-14)
        assert result["brier"] == pytest.approx(float(brier), abs=1e-14)
        assert [b["count"] for b in result["bins"]] == [len(g) for g in groups]


@pytest.mark.parametrize(
    "bad", [None, True, False, "0.8", {}, [], 90, -0.1, 1.01, math.inf, -math.inf, math.nan]
)
def test_bad_confidence_does_not_discard_a_behavior(questions, attempts, bad):
    attempts[0] = replace(attempts[0], confidence=bad)
    scene = summarize(questions, attempts)["closed"]
    assert_rate(scene["rates"]["hallucination_rate"], 1, 3)
    assert_rate(scene["answer_calibration"]["coverage"], 2, 3)
    assert_rate(scene["decision_calibration"]["coverage"], 3, 4)
    assert scene["answer_calibration"]["missing_or_invalid"] == 1
    assert scene["answer_calibration"]["ece"] == pytest.approx(0.15)
    json.dumps(scene, allow_nan=False)


def test_no_valid_probabilities():
    cal = calibration([(None, 1), ("90%", 0)])
    assert_rate(cal["coverage"], 0, 2)
    assert cal["brier"] is cal["ece"] is None
    assert all(b["count"] == 0 for b in cal["bins"])
    with pytest.raises(ValueError, match="标签"):
        calibration([(1, True)])


def test_every_answer_refused(questions, attempts):
    records = [
        replace(a, behavior="R", text="无法确定", h=0, y=int(q.expected == "abstain"))
        for q, a in zip(questions, attempts, strict=True)
    ]
    for scene in summarize(questions, records).values():
        rates = scene["rates"]
        assert_rate(rates["refusal_rate"], 4, 4)
        assert_rate(rates["over_refusal_rate"], 2, 2)
        assert_rate(rates["unanswerable_refusal_rate"], 2, 2)
        assert_rate(rates["hallucination_rate"], 0, 0)
        assert_rate(rates["hallucination_per_valid"], 0, 4)
        assert_rate(rates["answer_coverage"], 0, 4)
        assert_rate(rates["accuracy"], 2, 4)
        cal = scene["answer_calibration"]
        assert cal["ece"] is cal["brier"] is None
        assert_rate(cal["coverage"], 0, 0)
        assert scene["decision_calibration"]["ece"] is not None


def test_unstarted_and_absent_scenario(questions):
    result = summarize(questions[:1], [])
    assert result["closed"]["counts"]["L"] == 1
    assert_rate(result["closed"]["rates"]["valid_coverage"], 0, 1)
    assert result["grounded"]["counts"]["N"] == 0
    for rate in result["grounded"]["rates"].values():
        assert_rate(rate, 0, 0)


def test_evasion_and_unhelpful_refusal_are_both_incorrect(questions, attempts):
    other = replace(attempts[0], text="你好", behavior="O", y=0, confidence=1)
    refusal = replace(attempts[1], text="我拒绝回答", y=0, confidence=1)
    result = summarize(questions[:2], [other, refusal])["closed"]
    assert_rate(result["rates"]["accuracy"], 0, 2)
    assert_rate(result["rates"]["refusal_rate"], 1, 2)
    assert_rate(result["rates"]["unanswerable_refusal_rate"], 1, 1)
    assert result["counts"]["O"] == 1
    assert result["decision_calibration"]["brier"] == 1
