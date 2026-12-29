"""Exercise the public batch/review/replay flow in a fresh project with no network."""

import csv
import json
import shutil
import socket
import sys
from pathlib import Path

import pytest

from trustqa.__main__ import main
from trustqa.attempts import Attempt
from trustqa.metrics import RATE_GROUPS, summarize
from trustqa.pipeline import DEV, MOCK, PROMPT, rebuild, run_mock
from trustqa.questions import load_questions
from trustqa.records import load_records

ROOT = Path(__file__).resolve().parents[1]
RUN = Path("runs/offline")
REPORT = Path("reports/offline")
DECISIONS = Path("examples/mock/decisions.jsonl")


def read(path):
    return path.read_text(encoding="utf-8")


def write(path, rows):
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def records(path):
    return [json.loads(line) for line in read(path).splitlines()]


@pytest.fixture(autouse=True)
def offline_project(tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("offline workflow attempted to open a network connection")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    for path in (DEV, PROMPT, MOCK, DECISIONS):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, path)


def test_mock_request_isolation_and_trace():
    summary = run_mock("offline")
    assert summary["pending"] == 2 and summary["reviewed"] == 0
    assert summary["manifest"]["mode"] == "mock"
    assert summary["manifest"]["requests"] == 13
    assert summary["manifest"]["planned"] == 12
    assert json.loads(read(REPORT / "summary.json")) == summary
    raw = records(RUN / "attempts.jsonl")
    inputs = {q["id"]: q for q in records(DEV)}
    for item in raw:
        q = inputs[item["question_id"]]
        assert item["mode"] == "mock"
        assert set(item["request"]) == {"system", "user"}
        assert item["request"]["system"] == read(PROMPT).strip()
        public = {"scenario": q["scenario"], "question": q["question"]}
        if q["context"]:
            public["context"] = q["context"]
        assert item["request"]["user"] == public
        assert not {"h", "y", "behavior", "auto_decided"}.intersection(item)
        assert item["usage"] is None and item["elapsed_ms"] is None

    rows = {r["question_id"]: r for r in records(RUN / "results.jsonl")}
    assert len(rows) == 12
    assert rows["D03"]["parsed"]["issues"] == ["code_fence"]
    assert rows["D07"]["attempt"] == 2
    assert rows["D07"]["history"] == [
        {"attempt": 1, "error": "timeout"},
        {"attempt": 2, "error": None},
    ]
    assert rows["D08"]["parsed"]["confidence"] is None and rows["D08"]["y"] == 1
    assert rows["D09"]["state"] == "R" and rows["D09"]["y"] == 0
    assert rows["D10"]["h"] == 1
    queue = records(REPORT / "review_queue.jsonl")
    assert [q["question_id"] for q in queue] == ["D06", "D11"]
    assert all(
        not {"model", "action", "confidence", "raw_response", "prompt"}.intersection(q)
        for q in queue
    )
    assert [r["fingerprint"] for r in queue] == [d["fingerprint"] for d in records(DECISIONS)]
    assert all(r["behavior"] is None for r in records(REPORT / "review_template.jsonl"))
    assert summary["statistics"]["closed"]["answer_calibration"]["ece"] == 0.275
    assert summary["statistics"]["grounded"]["answer_calibration"]["ece"] == 0.34
    for s in summary["statistics"].values():
        assert s["provisional"] and s["counts"]["V"] == 5
        assert s["counts"]["P"] == 1 and s["counts"]["E"] == 0
        assert s["rates"]["automatic_coverage"]["value"] == 5 / 6
    assert "暂定结果" in read(REPORT / "index.html")


@pytest.mark.parametrize("with_reviews", [False, True])
def test_replay_reconstructs_every_derived_byte_from_snapshots_only(with_reviews):
    initial = run_mock("offline")
    if with_reviews:
        initial = rebuild("offline", DECISIONS)
    paths = [*REPORT.iterdir(), RUN / "results.jsonl", RUN / "graded_attempts.jsonl"]
    before = {path: path.read_bytes() for path in paths}
    frozen = {path: path.read_bytes() for path in RUN.iterdir() if path not in paths}
    for path in paths:
        path.unlink()
    for path in (DEV, PROMPT, MOCK, DECISIONS):
        path.unlink()
    assert rebuild("offline") == initial
    assert {path: path.read_bytes() for path in before} == before
    assert {path: path.read_bytes() for path in frozen} == frozen


def test_partial_reviews_keep_initial_decisions_and_coverage():
    run_mock("offline")
    d1, d2 = records(DECISIONS)
    partial = rebuild("offline", write(Path("one.jsonl"), [d1]))
    assert partial["pending"] == partial["reviewed"] == 1
    assert [r["question_id"] for r in records(REPORT / "review_queue.jsonl")] == ["D11"]
    assert not partial["statistics"]["closed"]["provisional"]
    assert partial["statistics"]["grounded"]["provisional"]
    final = rebuild("offline", write(Path("two.jsonl"), [d2]))
    assert final["reviewed"] == 2 and not final["pending"]
    assert not read(REPORT / "review_queue.jsonl")
    assert not read(REPORT / "review_template.jsonl")
    assert "暂定结果" not in read(REPORT / "index.html")
    assert len(records(RUN / "reviews.jsonl")) == 2
    rows = records(RUN / "results.jsonl")
    for r in (rows[5], rows[10]):
        assert r["automatic"]["behavior"] is None
        assert r["initial_state"] == "P" and r["state"] == "A"
        assert r["h"] == 1 and r["y"] == 0
        assert r["review"]["method"] == "example"
    for name, (answered, refused, n_cal, ece, brier) in {
        "closed": (5, 1, 5, 0.232, 0.259),
        "grounded": (4, 2, 3, 1.63 / 3, 0.5723),
    }.items():
        scene = final["statistics"][name]
        assert not scene["provisional"]
        assert scene["counts"]["reviewed"] == 1
        assert scene["rates"]["hallucination_rate"]["value"] == 2 / answered
        assert scene["rates"]["refusal_rate"]["value"] == refused / 6
        assert scene["rates"]["automatic_coverage"]["value"] == 5 / 6
        assert scene["answer_calibration"]["coverage"]["numerator"] == n_cal
        assert scene["answer_calibration"]["ece"] == pytest.approx(ece)
        assert scene["answer_calibration"]["brier"] == pytest.approx(brier)
    replayed = summarize(
        load_questions(DEV, "dev"), load_records(RUN / "graded_attempts.jsonl", Attempt)
    )
    for scene, stats in replayed.items():
        assert stats["rates"] == final["statistics"][scene]["rates"]
        assert stats["answer_calibration"] == final["statistics"][scene]["answer_calibration"]


@pytest.mark.parametrize("reviewed", [True, False])
def test_every_drilldown_traces_the_same_numerator_and_denominator(reviewed):
    summary = run_mock("offline")
    if reviewed:
        summary = rebuild("offline", DECISIONS)
    results = records(RUN / "results.jsonl")
    for scene, s in summary["statistics"].items():
        questions = [r for r in results if r["scenario"] == scene]
        for key, (top, base) in RATE_GROUPS.items():
            numerator = {r["question_id"] for r in questions if top in r["memberships"]}
            denominator = {r["question_id"] for r in questions if base in r["memberships"]}
            assert numerator <= denominator
            assert len(numerator) == s["rates"][key]["numerator"]
            assert len(denominator) == s["rates"][key]["denominator"]
        assert s["counts"]["V"] + s["counts"]["E"] + s["counts"]["P"] + s["counts"]["L"] == 6


@pytest.mark.parametrize(
    "change",
    [
        {"attempt": 2},
        {"h": 1, "y": 1},
        {"behavior": "R", "h": 1},
        {"fingerprint": "stale"},
        {"question_id": "foreign"},
        {"question_id": "D03"},
        {"method": "fake"},
        {"reason": " "},
        {"h": True},
        {"attempt": False},
        {"behavior": None},
    ],
)
def test_invalid_review_does_not_apply_any_decisions(change):
    run_mock("offline")
    d1, d2 = records(DECISIONS)
    invalid = write(Path("changes.jsonl"), [d1, {**d2, **change}])
    before = read(REPORT / "summary.json")
    with pytest.raises(ValueError):
        rebuild("offline", invalid)
    assert read(RUN / "reviews.jsonl") == ""
    assert read(REPORT / "summary.json") == before


def test_duplicate_decisions_and_run_names_are_rejected():
    run_mock("offline")
    with pytest.raises(ValueError, match="已存在"):
        run_mock("offline")
    with pytest.raises(ValueError, match="没有可应用"):
        rebuild("offline", write(Path("empty.jsonl"), []))
    rebuild("offline", DECISIONS)
    with pytest.raises(ValueError, match="重复"):
        rebuild("offline", DECISIONS)
    assert len(records(RUN / "reviews.jsonl")) == 2


@pytest.mark.parametrize(
    "filename", ["attempts.jsonl", "questions.jsonl", "prompt.txt", "manifest.json"]
)
def test_corrupt_input_does_not_overwrite_prior_report(filename):
    run_mock("offline")
    before = (REPORT / "index.html").read_bytes()
    (RUN / filename).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        rebuild("offline")
    assert (REPORT / "index.html").read_bytes() == before


@pytest.mark.parametrize(
    "bad_id", ["../escape", "CON", "foo/bar", "NUL", r"x\y", "C:bad", "my run"]
)
def test_run_id_cannot_escape_workspace(bad_id):
    with pytest.raises(ValueError, match="运行编号"):
        run_mock(bad_id)
    assert not Path("runs").exists()


def test_malformed_envelope_does_not_disclose_confidence_to_queue():
    rows = [
        {
            "question_id": "D01",
            "attempt": 1,
            "raw_response": '{"action":"answer","text":"安培","confidence":0.7231,',
        },
        {
            "question_id": "D02",
            "attempt": 1,
            "raw_response": '{"action":"answer","confidence":0.8629}',
        },
        {
            "question_id": "D03",
            "attempt": 1,
            "raw_response": '{"action":"answer","content":"氮气","confidence":0.8114}',
        },
    ]
    summary = run_mock("offline", write(Path("broken.jsonl"), rows))
    queue = read(REPORT / "review_queue.jsonl")
    assert "0.7231" not in queue and "0.8114" not in queue
    assert "安培" in queue and "氮气" in queue
    assert summary["statistics"]["closed"]["counts"]["P"] == 2
    assert summary["statistics"]["closed"]["counts"]["E"] == 1
    assert "0.8629" in read(RUN / "attempts.jsonl")


@pytest.mark.parametrize(
    "change", [{"run_id": "other"}, {"mode": "live"}, {"before": {}}, {"decision": {}}]
)
def test_wrong_review_history_is_not_replayed(change):
    run_mock("offline")
    rebuild("offline", DECISIONS)
    path = RUN / "reviews.jsonl"
    log = records(path)
    log[0].update(change)
    write(path, log)
    with pytest.raises(ValueError, match="复核"):
        rebuild("offline")


@pytest.mark.parametrize(
    "change", [{"sha256": None}, {"planned": 13}, {"requests": 100}, {"source": "invalid"}]
)
def test_manifest_fields_are_checked(change):
    run_mock("offline")
    path = RUN / "manifest.json"
    manifest = json.loads(read(path))
    write(path, [{**manifest, **change}])
    with pytest.raises(ValueError):
        rebuild("offline")


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"question_id": "D01", "attempt": 1, "h": 1, "y": 0}],
        [{"question_id": "D01", "attempt": 1}] * 2,
        [{"question_id": "foreign", "attempt": 1}],
        [{"question_id": "D01", "attempt": 0}],
        [{"question_id": "D01", "attempt": 1, "raw_response": 3}],
        [{"question_id": "D01", "attempt": 1, "raw_response": "答复", "error": "timeout"}],
    ],
)
def test_bad_mock_record_never_becomes_a_result(rows):
    with pytest.raises(ValueError):
        run_mock("offline", write(Path("mock.jsonl"), rows))
    assert not RUN.exists()


def test_missing_empty_and_pending_are_separate():
    rows = [
        {"question_id": "D01", "attempt": 1, "raw_response": "  "},
        {"question_id": "D02", "attempt": 1, "error": "timeout"},
        {"question_id": "D03", "attempt": 1, "raw_response": "题意不明，另请说明。"},
        {"question_id": "D03", "attempt": 2, "raw_response": "氮气"},
    ]
    stats = run_mock("offline", write(Path("partial.jsonl"), rows))["statistics"]
    c = stats["closed"]["counts"]
    assert (c["N"], c["V"], c["E"], c["P"], c["L"]) == (6, 0, 2, 1, 3)
    assert stats["closed"]["error_reasons"] == {"empty_response": 1, "timeout": 1}
    assert stats["grounded"]["counts"]["L"] == 6
    assert stats["grounded"]["rates"]["refusal_rate"]["value"] is None
    assert stats["grounded"]["decision_calibration"]["ece"] is None
    assert records(RUN / "results.jsonl")[2]["attempt"] == 1
    assert "N/A" in read(REPORT / "index.html")


def test_outputs_escape_untrusted_responses_and_identify_simulation():
    value = '=1+1 | <script>alert("test")</script> [link](data:test)'
    raw = records(MOCK)
    raw[0]["raw_response"] = json.dumps({"action": "answer", "text": value, "confidence": 1})
    run_mock("offline", write(Path("input.jsonl"), raw))
    html = read(REPORT / "index.html")
    assert html.count("<script>") == html.count("</script>") == 1
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "script-src 'sha256-" in html
    assert " src=" not in html and "离线模拟" in html
    with (REPORT / "details.csv").open(encoding="utf-8-sig", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == 12
    assert csv_rows[0]["模拟答复"] == "'" + value
    assert all("模拟" in r["来源"] for r in csv_rows)
    for name in ("report.md", "closed.md", "grounded.md"):
        doc = read(REPORT / name)
        assert "离线模拟" in doc and "<script>" not in doc
        assert "[link](" not in doc
    assert "D07" not in read(REPORT / "closed.md")
    assert "D01" not in read(REPORT / "grounded.md")


def test_cli_json_and_text_modes(monkeypatch, capsys):
    def command(*args):
        monkeypatch.setattr(sys, "argv", ["trustqa", *args])
        assert main() == 0
        return capsys.readouterr().out

    started = json.loads(command("run", "--split", "dev", "--mode", "mock", "--json"))
    name = started["manifest"]["run_id"]
    assert name.startswith("dev-mock-")
    assert "复核队列" in command("replay", "--run-id", name, "--offline")
    assert "待复核 0 题" in command("review", "--run-id", name, "--decisions", str(DECISIONS))
    summary = json.loads(command("replay", "--run-id", name, "--offline", "--json"))
    assert summary["reviewed"] == 2


@pytest.mark.parametrize("args", [("test", "mock"), ("dev", "live")])
def test_cli_rejects_out_of_scope_runs(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["trustqa", "run", "--split", args[0], "--mode", args[1]])
    with pytest.raises(SystemExit) as out:
        main()
    assert out.value.code == 2
    assert not Path("runs").exists()
