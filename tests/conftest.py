import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from trustqa.attempts import Attempt
from trustqa.questions import load_questions
from trustqa.records import load_records

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def questions():
    return load_questions(EXAMPLES / "questions.jsonl", "example")


@pytest.fixture
def attempts():
    return load_records(EXAMPLES / "graded_attempts.jsonl", Attempt)


@pytest.fixture
def write_rows(tmp_path):
    def write(rows, name="questions.jsonl"):
        path = tmp_path / name
        data = "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in rows)
        path.write_text(data, encoding="utf-8")
        return path

    return write


@pytest.fixture
def quota_rows(questions):
    """Synthetic copies used only in temporary directories to test quota checks."""

    def make(split):
        items = []
        sections = {
            "dev": [("常识", 0, [3, 1, 1, 1]), ("通知", 4, [3, 1, 1, 1])],
            "test": [
                ("常识", 0, [15, 8, 5, 2]),
                ("专业", 0, [15, 7, 5, 3]),
                ("通知", 4, [30, 15, 10, 5]),
            ],
        }
        for domain, offset, targets in sections[split]:
            for i, count in enumerate(targets):
                q = questions[offset + i]
                for _ in range(count):
                    key = f"{split}-{len(items)}"
                    items.append(
                        replace(
                            q,
                            split=split,
                            domain=domain,
                            id=key,
                            family_id=key,
                            question=f"{key} {q.question}",
                            context=f"{key} {q.context}" if q.context else None,
                        )
                    )
        return items

    return make
