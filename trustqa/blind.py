"""Mix model replies for evidence-based reading, keeping evaluation metadata private."""

from collections import Counter, defaultdict
from dataclasses import asdict
from math import ceil
from pathlib import Path

from .attempts import resolve
from .comparison import VALID
from .grading import parse_response, review_text
from .pipeline import (
    Decision,
    _apply,
    _evaluate,
    _paths,
    _review_history,
    _snapshot,
    _validate_before,
)
from .plan import CONDITIONS
from .questions import SCENARIOS
from .records import load_records
from .storage import digest, lines, save


def sample_ids(questions, group, seed, code, scene):
    """Stratify by expected task and initial behavior using a stable pseudorandom order."""
    strata = defaultdict(list)
    for q in questions:
        state = group[q.id]["initial_state"]
        if q.scenario == scene and state in VALID:
            strata[q.expected, state].append(q.id)

    def rank(qid):
        return digest(f"{seed}/{code}/{scene}/{qid}")

    population = [i for ids in strata.values() for i in ids]
    chosen = {min(ids, key=rank) for ids in strata.values()}
    n = max(len(chosen), ceil(len(population) / 10))
    chosen.update(sorted(set(population) - chosen, key=rank)[: n - len(chosen)])
    return sorted(chosen)


def _masked(q, r):
    return {
        "question_id": q.id,
        "attempt": r["attempt"],
        "fingerprint": r["fingerprint"],
        "scenario": q.scenario,
        "question": q.question,
        "context": q.context,
        "text": review_text(parse_response(r["raw_response"])),
        "expected": q.expected,
        "reference": q.reference,
        "aliases": q.aliases,
        "evidence": q.evidence,
        "rubric": q.rubric,
    }


def export(report, plan, questions, groups):
    seed = plan["settings"]["sample_seed"]
    counts, queue, forms, readable = {}, [], [], []
    methods = Counter()
    for code in CONDITIONS:
        group = groups[code]
        counts[code] = {}
        for scene in SCENARIOS:
            sample = sample_ids(questions, group, seed, code, scene)
            info = {
                "automatic": 0,
                "initial_pending": 0,
                "adjudicated": 0,
                "sample": sample,
                "checked": [],
                "disagreements": [],
                "extra_checks": [],
            }
            for q in questions:
                r = group[q.id]
                if q.scenario != scene or r["initial_state"] not in VALID | {"P"}:
                    continue
                pending = r["initial_state"] == "P"
                masked = _masked(q, r)
                readable.append(masked)
                info["initial_pending" if pending else "automatic"] += 1
                if r["review"]:
                    methods[r["review"]["method"]] += 1
                    if pending:
                        info["adjudicated"] += 1
                    else:
                        key = "checked" if q.id in sample else "extra_checks"
                        info[key].append(q.id)
                        if any(r["automatic"][k] != r["review"][k] for k in ("behavior", "h", "y")):
                            info["disagreements"].append(q.id)
                elif pending or q.id in sample:
                    queue.append(masked)
            counts[code][scene] = info
    queue.sort(key=lambda r: (r["question_id"], r["fingerprint"]))
    readable.sort(key=lambda r: (r["question_id"], r["fingerprint"]))
    save(report / "blind.jsonl", lines(readable))
    for row in queue:
        forms.append(
            {
                **{k: row[k] for k in ("question_id", "attempt", "fingerprint")},
                "behavior": None,
                "h": None,
                "y": None,
                "reason": "",
                "reviewer": "",
                "method": "human",
            }
        )
    save(report / "review_queue.jsonl", lines(queue))
    save(report / "review_template.jsonl", lines(forms))
    return {"seed": seed, "by_condition": counts, "remaining": len(queue), "methods": dict(methods)}


def apply_batch(run_id: str, path: Path):
    """Route each blinded decision by fingerprint. Validate all four groups before writing."""
    from tempfile import TemporaryDirectory

    from .pilot import _exclusive, _publish, read_pilot
    from .pipeline import rebuild

    root, _ = _paths(run_id)
    with _exclusive(root):
        plan, rows, status = read_pilot(run_id)
        if plan["split"] != "test" or status != "finished":
            raise ValueError("合并复核仅用于已结束采集的正式实验")
        decisions = load_records(path, Decision)
        if not decisions or any(d.method == "example" for d in decisions):
            raise ValueError("需要真实复核决定")
        incoming = {d.fingerprint: d for d in decisions}
        if len(incoming) != len(decisions):
            raise ValueError("复核指纹重复")
        subsets = {}
        for code in CONDITIONS:
            rid = plan["conditions"][code]["run_id"]
            folder, _ = _paths(rid)
            meta, qs, raw = _snapshot(folder)
            if raw != [r for r in rows if r["condition"] == code]:
                raise ValueError("复核对象与正式记录不一致")
            attempts, traces = _evaluate(qs, raw, meta)
            log, existing = _review_history(folder, meta)
            final, details, _ = _apply(qs, attempts, traces, existing, meta)
            _validate_before(log, existing, details)
            batch = [
                incoming.pop(d["fingerprint"]) for d in details if d["fingerprint"] in incoming
            ]
            if batch:
                final, _, _ = _apply(qs, attempts, traces, existing + batch, meta)
                subsets[rid] = batch
            # Check refusal/correctness consistency in every group before writing to any group.
            resolve(qs, final)
        if incoming:
            raise ValueError("有复核指纹不属于本批次")
        with TemporaryDirectory(dir=root) as tmp:
            for rid, batch in subsets.items():
                subset = Path(tmp) / (rid + ".jsonl")
                save(subset, lines(asdict(d) for d in batch))
                rebuild(rid, subset)
        return _publish(plan, rows, status)
