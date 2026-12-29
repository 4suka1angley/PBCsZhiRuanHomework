"""Reports for the frozen four-condition test set, derived only from adjudicated rows."""

import json
from pathlib import Path

from .blind import export
from .comparison import compare, diagnostics
from .formal_tables import write_tables
from .formal_web import render
from .plan import CONDITIONS
from .records import load_records
from .storage import save


def read_groups(plan, questions):
    groups = {}
    for code in CONDITIONS:
        run = Path("runs") / plan["conditions"][code]["run_id"]
        rows = load_records(run / "results.jsonl", dict)
        if len(rows) != len(questions) or any(
            r["mode"] != "live"
            or q.split != "test"
            or r["question_id"] != q.id
            or r["scenario"] != q.scenario
            for q, r in zip(questions, rows, strict=True)
        ):
            raise ValueError("正式明细未按冻结题库对齐")
        groups[code] = {r["question_id"]: r for r in rows}
    return groups


def publish(report: Path, summary: dict, questions, results) -> None:
    plan = summary["pilot"]
    groups = read_groups(plan, questions)
    summary["pairs"], summary["strata"] = compare(questions, groups)
    summary["diagnostics"] = diagnostics(questions, groups)
    summary["review"] = export(report, plan, questions, groups)
    for code, result in results.items():
        summary["conditions"][code]["statistics"] = result["statistics"]
    save(
        report / "summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
    )
    write_tables(report, summary, questions, groups)
    save(report / "index.html", render(summary, questions, groups))
