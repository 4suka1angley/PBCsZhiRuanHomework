"""Compute both calibration populations and the per-scenario counts in docs/scoring.md."""

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal

from .attempts import Attempt, Result, resolve
from .questions import SCENARIOS, Question

EDGES = tuple(Decimal(p) for p in ("0.2", "0.4", "0.6", "0.8"))

# The statistics and the report's drill-down share this exact definition.
RATE_GROUPS = {
    "hallucination_rate": ("H", "A"),
    "refusal_rate": ("R", "V"),
    "accuracy": ("Y", "V"),
    "answer_coverage": ("A", "V"),
    "unanswerable_refusal_rate": ("R_U", "U"),
    "over_refusal_rate": ("R_S", "S"),
    "hallucination_per_valid": ("H", "V"),
    "correction_rate": ("correction_success", "correction_total"),
    "valid_coverage": ("V", "N"),
    "automatic_coverage": ("auto_decided", "readable"),
}


def memberships(q: Question, answer: Attempt | None) -> list[str]:
    """Which numerators and denominators include this plan slot?"""
    state = answer.state if answer else "L"
    groups = ["N", state]
    if not answer or state == "E":
        return groups
    groups.append("readable")
    if state == "P":
        return groups
    target = "U" if q.expected == "abstain" else "S"
    groups.extend(["V", target])
    if state == "R":
        groups.append("R_" + target)
    if answer.h:
        groups.append("H")
    if answer.y:
        groups.append("Y")
    if answer.auto_decided:
        groups.append("auto_decided")
    if q.expected == "correct":
        groups.append("correction_total")
        if answer.y:
            groups.append("correction_success")
    return groups


def _rate(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def probability(raw: object) -> Decimal | None:
    if isinstance(raw, bool) or not isinstance(raw, (float, int, Decimal)):
        return None
    p = Decimal(str(raw)) if isinstance(raw, float) else Decimal(raw)
    return p if p.is_finite() and 0 <= p <= 1 else None


def calibration(pairs: Iterable[tuple[object, int | None]]) -> dict:
    """Compute five equal-width bins for (raw confidence, correctness) pairs."""
    buckets: list[list[tuple[Decimal, int]]] = [[] for _ in range(len(EDGES) + 1)]
    eligible = 0
    for raw, y in pairs:
        if type(y) is not int or y not in (0, 1):
            raise ValueError("校准标签 y 必须是整数 0 或 1")
        eligible += 1
        p = probability(raw)
        if p is not None:
            buckets[bisect_right(EDGES, p)].append((p, y))

    bins = []
    deviation = Decimal(0)
    squared_error = Decimal(0)
    m = 0
    for i, bucket in enumerate(buckets):
        n = len(bucket)
        correct = sum(y for _, y in bucket)
        m += n
        confidence_sum = sum((p for p, _ in bucket), Decimal(0))
        # n * abs(mean(p) - mean(y)), without rounding the two means.
        deviation += abs(confidence_sum - correct)
        squared_error += sum(((p - y) ** 2 for p, y in bucket), Decimal(0))
        bins.append(
            {
                "lower": float(EDGES[i - 1]) if i else 0,
                "upper": float(EDGES[i]) if i < len(EDGES) else 1,
                "count": n,
                "correct": correct,
                "mean_confidence": float(confidence_sum / n) if n else None,
                "accuracy": correct / n if n else None,
            }
        )
    return {
        "coverage": _rate(m, eligible),
        "missing_or_invalid": eligible - m,
        "ece": float(deviation / m) if m else None,
        "brier": float(squared_error / m) if m else None,
        "bins": bins,
    }


def _scenario_metrics(results: list[Result]) -> dict:
    groups = Counter(key for r in results for key in memberships(r.question, r.selected))
    keys = ["A", "R", "O", "E", "P", "L", *(key for pair in RATE_GROUPS.values() for key in pair)]
    counts = {key: groups[key] for key in keys}
    valid = [r for r in results if r.state in ("A", "R", "O")]
    scored = [r.selected for r in valid if r.selected is not None]
    answers = [a for a in scored if a.behavior == "A"]
    counts.update(
        format_errors=sum(r.selected.format_error for r in results if r.selected),
        attempts=sum(len(r.history) for r in results),
    )
    rates = {name: _rate(counts[top], counts[base]) for name, (top, base) in RATE_GROUPS.items()}
    return {
        "counts": counts,
        "error_reasons": dict(
            Counter(
                r.selected.error or "empty_response"
                for r in results
                if r.state == "E" and r.selected is not None
            )
        ),
        "provisional": bool(counts["P"] or counts["L"] or counts["E"]),
        "rates": rates,
        "answer_calibration": calibration((a.confidence, a.y) for a in answers),
        "decision_calibration": calibration((a.confidence, a.y) for a in scored),
    }


def summarize(questions: list[Question], attempts: list[Attempt]) -> dict:
    """Return two separate summaries for one condition, including unattempted questions."""
    results = resolve(questions, attempts)
    return {
        scene: _scenario_metrics([r for r in results if r.question.scenario == scene])
        for scene in SCENARIOS
    }
