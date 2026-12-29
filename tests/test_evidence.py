"""Recompute the public phase-four evidence without current prompts, labels, keys or network."""

import json
import shutil
import socket
import sys
from collections import Counter
from pathlib import Path

import pytest

from trustqa import providers
from trustqa.__main__ import main
from trustqa.evidence import read_archive, restore
from trustqa.pilot import read_pilot, replay_pilot, run_pilot
from trustqa.plan import CONDITIONS
from trustqa.storage import digest, encode, save

ROOT = Path(__file__).resolve().parents[1]
RID = "dev4-20261229"
ARCHIVE = Path("evidence") / RID


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("replay must be offline")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(providers, "credential", forbidden)
    monkeypatch.setattr(providers, "complete", forbidden)
    shutil.copytree(ROOT / ARCHIVE, tmp_path / ARCHIVE)
    monkeypatch.chdir(tmp_path)


def test_real_attempts_restored_from_public_evidence(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["trustqa", "replay", "--run-id", RID, "--offline", "--json"])
    assert main() == 0
    s = json.loads(capsys.readouterr().out)
    assert (
        s["status"] == "finished" and s["pilot"]["planned"] == 48 and s["pilot"]["split"] == "dev"
    )
    t = s["totals"]
    assert t["V"] == t["usage_count"] == t["received"] == t["protocol_ok"] == t["requests"] == 48
    assert t["E"] == t["P"] == t["L"] == t["retries"] == t["unknown_usage"] == 0
    assert t["reviewed"] == 26 and (t["prompt_tokens"], t["completion_tokens"]) == (8912, 1452)
    assert (t["idle_cny"], t["peak_cny"]) == ("0.00955640", "0.01760440")
    assert s["forecasts"][-1]["peak_cny"] == "0.17604400"
    plan, attempts, status = read_pilot(RID)
    proof = json.loads((ARCHIVE / "manifest.json").read_text("utf-8"))["resume"]
    assert status == "finished" and proof["first_batch"] == 4 and proof["additional_requests"] == 44
    assert digest(encode(attempts[:4])) == proof["first_rows_sha256"]
    assert [x["condition"] for x in attempts] == list(CONDITIONS) * 12
    questions = {
        q["id"]: q
        for q in map(json.loads, (ARCHIVE / "questions.jsonl").read_text("utf-8").splitlines())
    }
    assert Counter(r["question_id"] for r in attempts) == {f"D{i:02}": 4 for i in range(1, 13)}
    for row in attempts:
        q = questions[row["question_id"]]
        assert row["model"] == row["actual_model"] == plan["conditions"][row["condition"]]["model"]
        assert row["attempt"] == 1 and row["finish_reason"] == "stop"
        system, user = row["request"]["messages"]
        assert system == {
            "role": "system",
            "content": (ARCHIVE / (row["prompt"] + ".txt")).read_text("utf-8"),
        }
        expected = {k: q[k] for k in ("scenario", "question")}
        if q["scenario"] == "grounded":
            expected["context"] = q["context"]
        assert user["role"] == "user" and json.loads(user["content"]) == expected
        assert not row["request"].get("tools") and not row["request"].get("enable_search")
        assert row["request"]["temperature"] == 0 and row["request"]["max_tokens"] == 256
    overview = (Path("reports") / RID / "index.html").read_text("utf-8")
    assert overview.count("<article ") == 48 and overview.count('<details id="case-') == 12
    for code in CONDITIONS:
        name = RID + "-" + code
        details = list(
            map(json.loads, (Path("runs") / name / "results.jsonl").read_text("utf-8").splitlines())
        )
        assert len(details) == 12
        assert all(not r["review"] or r["review"]["method"] == "codex" for r in details)
        child = (Path("reports") / name / "index.html").read_text("utf-8")
        assert "真实 API" in child and "离线模拟" not in child
        assert f"../{RID}/index.html" in child
        for qid in questions:
            assert f"../{name}/index.html#case-{qid}" in overview and f'id="case-{qid}"' in child
        wrong = {d["question_id"] for d in details if d["h"]}
        assert wrong == ({"D04", "D10"} if code[0] == "B" else set())
    before = {
        p: p.read_bytes()
        for root in ("reports", "runs")
        for p in Path(root).rglob("*")
        if p.is_file()
    }
    assert replay_pilot(RID) == s
    assert all(p.read_bytes() == content for p, content in before.items())


def test_damaged_archive_is_rejected_without_materialization():
    path = ARCHIVE / "B0.reviews.jsonl"
    save(path, path.read_text("utf-8") + "\n")
    with pytest.raises(ValueError, match="校验失败"):
        restore(RID)
    assert not Path("runs").exists()


def test_restore_never_overwrites_an_existing_review():
    path = Path("runs") / (RID + "-A1")
    path.mkdir(parents=True)
    save(path / "reviews.jsonl", "keep")
    with pytest.raises(ValueError, match="覆盖"):
        restore(RID)
    assert (path / "reviews.jsonl").read_text("utf-8") == "keep"


def test_archived_id_cannot_be_charged_a_second_time():
    for folder in ("configs", "prompts", "examples", "data"):
        shutil.copytree(ROOT / folder, Path(folder))
    config = Path("configs/dev.toml")
    for resume in (True, False):
        with pytest.raises(ValueError, match="归档"):
            run_pilot(config, resume=resume)
    restore(RID)
    assert run_pilot(config, resume=True)["totals"]["requests"] == 48


def test_archive_does_not_store_secrets_or_private_thoughts():
    for content in read_archive(RID).values():
        assert not providers.TOKEN.search(content)
        assert not any(
            x in content for x in ("Authorization", "Bearer ", "reasoning_content", "APIs.txt")
        )
