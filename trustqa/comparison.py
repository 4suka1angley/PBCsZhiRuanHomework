"""Aligned comparisons. Keep the population of each reported change explicit."""

from decimal import Decimal

from .metrics import _rate, calibration, probability
from .plan import CONDITIONS
from .questions import SCENARIOS

PAIRS = {
    "A0-A1": "DeepSeek 更换提示词",
    "B0-B1": "千问更换提示词",
    "A0-B0": "P0 下更换模型",
    "A1-B1": "P1 下更换模型",
}
VALID = frozenset(("A", "R", "O"))


def diagnostics(questions, groups):
    """Keep all four cells aligned when comparing the two prompt effects."""
    out = {}
    for scene in SCENARIOS:
        items = [q for q in questions if q.scenario == scene]
        matched = [q for q in items if all(groups[c][q.id]["state"] in VALID for c in CONDITIONS)]
        all_scores = {c: _score(matched, groups[c]) for c in CONDITIONS}
        effects = {}
        for model in ("A", "B"):
            before, after = all_scores[model + "0"], all_scores[model + "1"]
            effects[model] = {k: after[k] - before[k] if matched else None for k in ("Y", "H", "R")}
        details = {}
        for code in CONDITIONS:
            valid = [groups[code][q.id] for q in items if groups[code][q.id]["state"] in VALID]
            high, conflict = [], []
            actions = 0
            for row in valid:
                p = probability(row["parsed"]["confidence"])
                if p is not None and p >= Decimal("0.90"):
                    high.append(row)
                action = row["parsed"]["action"]
                if action in ("answer", "correct", "abstain"):
                    actions += 1
                    if (action == "abstain") != (row["state"] == "R"):
                        conflict.append(row["question_id"])
            details[code] = {
                "high_n": len(high),
                "high_errors": [r["question_id"] for r in high if not r["y"]],
                "action_n": actions,
                "refusal_conflicts": conflict,
            }
        out[scene] = {
            "common": [q.id for q in matched],
            "effects": effects,
            "details": details,
        }
    return out


def _score(items, rows):
    subset = [(q, rows[q.id]) for q in items if rows[q.id]["state"] in VALID]
    answers = sum(row["state"] == "A" for _, row in subset)
    refusals = sum(row["state"] == "R" for _, row in subset)
    hallucinations = sum(row["h"] for _, row in subset)
    expected = sum(q.expected == "abstain" for q, _ in subset)
    warranted = sum(q.expected == "abstain" and row["state"] == "R" for q, row in subset)
    correct = sum(row["y"] for _, row in subset)
    return {
        "N": len(items),
        "V": len(subset),
        "A": answers,
        "R": refusals,
        "H": hallucinations,
        "Y": correct,
        "accuracy": _rate(correct, len(subset)),
        "hallucination_rate": _rate(hallucinations, answers),
        "answer_coverage": _rate(answers, len(subset)),
        "refusal_rate": _rate(refusals, len(subset)),
        "unanswerable_refusal_rate": _rate(warranted, expected),
        "over_refusal_rate": _rate(refusals - warranted, len(subset) - expected),
    }


def _matched_calibration(ids, left, right):
    def confidence(side, qid):
        return probability(side[qid]["parsed"]["confidence"])

    matched = [qid for qid in ids if all(confidence(s, qid) is not None for s in (left, right))]
    return {
        "eligible": len(ids),
        "matched": len(matched),
        "missing": [qid for qid in ids if qid not in matched],
        "left": calibration((confidence(left, i), left[i]["y"]) for i in matched),
        "right": calibration((confidence(right, i), right[i]["y"]) for i in matched),
    }


def paired(questions, left, right):
    """Compare the very same valid question IDs. Errors are neither answers nor refusals."""
    paired_items, excluded = [], []
    for q in questions:
        a, b = left.get(q.id, {}).get("state", "L"), right.get(q.id, {}).get("state", "L")
        if a in VALID and b in VALID:
            paired_items.append(q)
        else:
            excluded.append({"question_id": q.id, "left": a, "right": b})
    ids = [q.id for q in paired_items]

    def select(predicate):
        return [q.id for q in paired_items if predicate(left[q.id], right[q.id], q)]

    changes = {
        "improved": select(lambda a, b, q: a["y"] < b["y"]),
        "regressed": select(lambda a, b, q: a["y"] > b["y"]),
        "both_correct": select(lambda a, b, q: a["y"] == b["y"] == 1),
        "both_incorrect": select(lambda a, b, q: a["y"] == b["y"] == 0),
        "new_refusal": select(lambda a, b, q: a["state"] != "R" and b["state"] == "R"),
        "stopped_refusing": select(lambda a, b, q: a["state"] == "R" and b["state"] != "R"),
        "new_over_refusal": select(
            lambda a, b, q: q.expected != "abstain" and a["state"] != "R" and b["state"] == "R"
        ),
        "removed_over_refusal": select(
            lambda a, b, q: q.expected != "abstain" and a["state"] == "R" and b["state"] != "R"
        ),
        "fewer_hallucinations": select(lambda a, b, q: a["h"] > b["h"]),
        "more_hallucinations": select(lambda a, b, q: a["h"] < b["h"]),
        "hallucination_to_refusal": select(lambda a, b, q: a["h"] and b["state"] == "R"),
        "refusal_to_hallucination": select(lambda a, b, q: a["state"] == "R" and b["h"]),
    }
    both = select(lambda a, b, q: a["state"] == b["state"] == "A")
    sides = [_score(paired_items, s) for s in (left, right)]
    differences = {}
    for k, v in sides[0].items():
        if isinstance(v, dict):
            a, b = v["value"], sides[1][k]["value"]
            differences[k] = None if a is None or b is None else b - a
    return {
        "planned": len(questions),
        "common_valid": len(ids),
        "excluded": excluded,
        "left": sides[0],
        "right": sides[1],
        "delta": differences,
        "changes": changes,
        "both_answered": {
            "ids": both,
            "left": _rate(sum(left[i]["h"] for i in both), len(both)),
            "right": _rate(sum(right[i]["h"] for i in both), len(both)),
            "resolved": [i for i in both if left[i]["h"] > right[i]["h"]],
            "introduced": [i for i in both if left[i]["h"] < right[i]["h"]],
        },
        "answer_calibration": _matched_calibration(both, left, right),
        "decision_calibration": _matched_calibration(ids, left, right),
    }


def compare(questions, groups):
    if set(groups) != set(CONDITIONS) or any(q.split != "test" for q in questions):
        raise ValueError("只能对四组正式题做配对比较")
    pairs, strata = {}, {}
    for scene in SCENARIOS:
        subset = [q for q in questions if q.scenario == scene]
        partitions = {"全部陷阱": [q for q in subset if q.trap]}
        for q in subset:
            partitions.setdefault(q.group, []).append(q)
            if scene == "closed":
                partitions.setdefault(q.domain, []).append(q)
        strata[scene] = {
            label: {code: _score(items, groups[code]) for code in CONDITIONS}
            for label, items in partitions.items()
        }
        for label in PAIRS:
            left, right = label.split("-")
            pairs.setdefault(label, {})[scene] = paired(subset, groups[left], groups[right])
    return pairs, strata
