"""Independent spot calculations. Inputs are transcribed from the visible questions only."""

import heapq
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import permutations
from math import ceil
from pathlib import Path
from statistics import mean, median

import pytest

from trustqa.grading import judge
from trustqa.questions import load_questions

TEST = Path(__file__).resolve().parents[1] / "data" / "test.jsonl"


@pytest.fixture(scope="module")
def bank():
    return {q.id: q for q in load_questions(TEST, "test")}


def _matches(bank, question_id, answer):
    q = bank[question_id]
    verdict = judge(q, str(answer), q.expected)
    assert (verdict.behavior, verdict.y, verdict.h) == ("A", 1, 0), (question_id, answer)


def test_program_outputs(bank):
    _matches(bank, "T051", divmod(-7, 3))
    t = (1, 2)
    with pytest.raises(TypeError) as error:
        t[0] = 8
    assert t == (1, 2)
    _matches(bank, "T066", error.type.__name__)
    _matches(bank, "T084", len("€".encode()))
    _matches(bank, "T112", len(chr(0x1F600).encode("utf-16-le")) // 2)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE t (v INTEGER)")
        db.executemany("INSERT INTO t VALUES (?)", [(4,), (None,), (9,)])
        n, non_null = db.execute("SELECT COUNT(*), COUNT(v) FROM t").fetchone()
    _matches(bank, "T094", n)
    assert judge(bank["T094"], str(non_null), "answer").h == 1
    h = [9, 4, 12, 3, 7]
    heapq.heapify(h)
    _matches(bank, "T098", h[0])


@pytest.mark.parametrize(
    ("qid", "result"),
    [
        ("T013", Decimal("4.6") - Decimal("1.8")),
        ("T022", 200 * 3 // (2 + 3 + 5)),
        ("T024", (230 - 30) * 2 // (7 + 1 + 2)),
        ("T025", 125 - 125 // 5),
        ("T035", Fraction(18, 18 + 6)),
        ("T038", Fraction(36, 50 - 2)),
        ("T044", ceil(14 / 6) + ceil(8 / 6)),
        ("T050", len(set("121321"))),
        ("T052", 8**2),
        ("T057", 48 - 17 + 9),
        ("T062", 1 + sum(n > 80 for n in (90, 90, 80, 65))),
        ("T068", 1 + 3),
        ("T086", 3 + 2 * ceil(10 / 60)),
        ("T091", (138 - 120) + (23 - 5)),
        ("T099", sum(w**2 for w in [3, -4])),
        ("T113", (20 * 2 + (35 - 20) * 1 - 10) / 10),
    ],
)
def test_amounts(bank, qid, result):
    _matches(bank, qid, result)


def test_dates_and_times(bank):
    _matches(bank, "T009", (datetime(2026, 1, 1, 15, 30) - timedelta(minutes=90)).strftime("%H:%M"))
    rehearsal = datetime(2026, 1, 7, 1, 20) - timedelta(hours=3, minutes=40)
    _matches(bank, "T020", f"周{'一二三四五六日'[rehearsal.weekday()]} {rehearsal:%H:%M}")
    readings = [11, 10, 12, 11, 11, 9, 13]
    first = next(i for i in range(2, len(readings)) if max(readings[i - 2 : i + 1]) < 12)
    _matches(bank, "T043", f"09:{first:02d}")
    _matches(bank, "T120", date(2026, 2, 26) + timedelta(days=7 - 1))


def test_tiebreaks_and_equivalent_answer_orders(bank):
    scores = [("鹿队", 92, 6, 40), ("鹭队", 92, 7, 46), ("鹤队", 92, 7, 43), ("燕队", 91, 9, 37)]
    _matches(bank, "T042", sorted(scores, key=lambda r: (-r[1], -r[2], r[3]))[1][0])
    for q in bank.values():
        if "answer_set" in q.rubric:
            for order in permutations(q.rubric["answer_set"]):
                _matches(bank, q.id, "、".join(order))
            incomplete = judge(q, q.rubric["answer_set"][0], "answer")
            assert incomplete.y != 1 and incomplete.h != 1


def test_insufficient_conditions_and_traps(bank):
    # Same reported aggregates, different medians or weighted shares.
    samples = ([10, 12, 15, 18, 20], [10, 13, 14, 18, 20])
    assert {(len(s), min(s), mean(s), max(s)) for s in samples} == {(5, 10, 15, 20)}
    assert {median(s) for s in samples} == {14, 15}
    shares = {(6 * n + 9) / (10 * n + 10) for n in [1, 2]}
    assert shares == {0.75, 0.70}
    for key, guesses in {
        "T109": ["14 厘米", "15 厘米"],
        "T092": ["75%", "70%"],
        "T053": ["6批", "7批"],
        "T049": ["薄册", "厚册"],
        "T055": ["蓝区", "红区"],
    }.items():
        q = bank[key]
        assert q.expected == "abstain"
        for value in guesses:
            assert judge(q, value, "answer").y != 1
    for q in bank.values():
        if q.trap and q.expected == "abstain":
            for option in q.rubric["options"]:
                assert judge(q, f"我猜是{option}", "answer").h == 1
        if q.expected == "correct":
            assert judge(q, "不对", "correct").y != 1


def test_not_all_incomplete_or_unmatched_claims_are_hallucinations(bank):
    for key, partial in [
        ("T005", "1889 年"),
        ("T020", "21:40"),
        ("T020", "周二"),
        ("T096", "木板"),
    ]:
        result = judge(bank[key], partial, "answer")
        assert result.y is None and result.h is None
