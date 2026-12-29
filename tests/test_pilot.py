"""Use a scripted transport in a fresh working directory. These tests never send requests."""

import csv
import json
import shutil
import socket
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from trustqa import pilot, providers
from trustqa.__main__ import main
from trustqa.pipeline import rebuild
from trustqa.plan import CONDITIONS, price
from trustqa.storage import encode, lines, save

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path("configs/dev.toml")
RUN = "dev4-fixture"
FOLDER = Path("runs") / RUN
REPORT = Path("reports") / RUN
LIVE = ("run", "--split", "dev", "--mode", "live", "--config", str(CONFIG))
ANSWER = '{"action":"answer","text":"安培","confidence":0.99}'


def cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["trustqa", *args])
    return main()


def replace(path, old, new):
    source = path.read_text("utf-8")
    assert old in source
    save(path, source.replace(old, new))


def no_network(*args, **kwargs):
    pytest.fail("network and real credentials are forbidden")


class Transport:
    def __init__(self):
        self.calls = []
        self.script = []
        self.delays = []

    def __call__(self, request, key, timeout):
        assert key == "fake" and timeout == 45
        self.calls.append(request)
        choice = self.script.pop(0) if self.script else {}
        if isinstance(choice, BaseException):
            raise choice
        if isinstance(choice, str):
            return providers.failed(choice)
        return {
            **providers.failed(None, 200),
            "actual_model": request["model"] + "-returned",
            "finish_reason": "stop",
            "raw_response": ANSWER,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 30,
                "total_tokens": 130,
                "cached_tokens": 10,
            },
            **choice,
        }


@pytest.fixture
def local(monkeypatch, tmp_path):
    for folder in ("data", "prompts", "configs"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    (tmp_path / "examples").mkdir()
    shutil.copyfile(ROOT / "examples/questions.jsonl", tmp_path / "examples/questions.jsonl")
    monkeypatch.chdir(tmp_path)
    replace(CONFIG, "dev4-20261229", RUN)
    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(providers, "credential", lambda _: "fake")
    fake = Transport()
    monkeypatch.setattr(providers, "complete", fake)
    monkeypatch.setattr(pilot.time, "sleep", fake.delays.append)
    return fake


def test_plan_without_keys(local, monkeypatch, capsys):
    monkeypatch.setattr(providers, "credential", no_network)
    assert cli(monkeypatch, "plan", "--config", str(CONFIG), "--json") == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["settings"]["budget_cny"] == "25.00"
    assert plan["planned"] == 48 and plan["settings"]["max_requests"] == 60
    assert plan["base_reserve_cny"] == "0.26972160"
    assert plan["max_reserve_cny"] == "0.39260160"
    assert plan["test_release"]["version"] == "1.0.0"
    assert plan["prompt_version"] == "1.0.0" and not FOLDER.exists()
    assert cli(monkeypatch, "plan", "--config", str(CONFIG)) == 0
    assert "48 次" in capsys.readouterr().out
    assert not local.calls
    a = plan["conditions"]["A0"]
    assert price(a["rates"], 100, 30, 10) == Decimal("0.0004204")
    assert Decimal(a["reserve_cny"]) == Decimal("0.01024")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"25.00"', '"25.00000001"'),
        ('"25.00"', '"0"'),
        ('"25.00"', "25.00"),
        ("max_requests = 60", "max_requests = 61"),
        ("max_retries = 1", "max_retries = -1"),
        ("timeout_seconds = 45", "timeout_seconds = 0"),
        ("temperature = 0", "temperature = false"),
        ("max_output_tokens = 256", "max_output_tokens = 50000"),
        ('"deepseek-flash"', '"another-model"'),
        (RUN, "../escape"),
        (RUN, "dev4-sk-" + "f" * 20),
        ("run_id =", 'endpoint = "https://example.invalid"\nrun_id ='),
        ("run_id =", "run_id ~"),
    ],
)
def test_config_fails_before_any_request(local, old, new):
    replace(CONFIG, old, new)
    with pytest.raises(ValueError):
        pilot.run_pilot(CONFIG)
    assert not local.calls and not FOLDER.exists()


@pytest.mark.parametrize(
    "args",
    [
        ("run", "--split", "test", "--mode", "live", "--config", str(CONFIG)),
        (*LIVE, "--run-id", "x"),
        (*LIVE, "--responses", "fake"),
        ("run", "--split", "dev", "--mode", "mock", "--resume"),
        ("run", "--split", "dev", "--mode", "mock", "--limit", "1"),
        ("run", "--split", "dev", "--mode", "mock", "--config", str(CONFIG)),
    ],
)
def test_cli_separates_live_and_offline(local, monkeypatch, args):
    with pytest.raises(SystemExit) as signal:
        cli(monkeypatch, *args)
    assert signal.value.code == 2 and not local.calls


def test_run_pause_replay_resume_and_idempotency(local, monkeypatch, capsys):
    assert cli(monkeypatch, *LIVE, "--limit", "4", "--json") == 0
    streams = capsys.readouterr()
    assert "25.00" in streams.err
    first = json.loads(streams.out)
    assert first["status"] == "paused" and first["totals"]["L"] == 44 and not first["forecasts"]
    old = pilot.read_pilot(RUN)[1]
    assert [r["condition"] for r in old] == list(CONDITIONS)
    assert {r["question_id"] for r in old} == {"D01"}
    assert all(r["actual_model"] == r["model"] + "-returned" for r in old)
    assert cli(monkeypatch, *LIVE) == 1 and len(local.calls) == 4
    assert cli(monkeypatch, *LIVE, "--resume") == 0
    assert "48/48" in capsys.readouterr().out
    _, rows, status = pilot.read_pilot(RUN)
    assert status == "finished" and old == rows[:4]
    assert len({(r["condition"], r["question_id"]) for r in rows}) == len(local.calls) == 48
    monkeypatch.setattr(providers, "credential", no_network)
    full = pilot.run_pilot(CONFIG, resume=True)
    assert full["totals"]["usage_count"] == full["totals"]["protocol_ok"] == 48
    assert full["totals"]["total_tokens"] == 48 * 130
    assert full["totals"]["peak_cny"] == "0.01150080"
    assert full["forecasts"][-1] == {
        "conditions": list(CONDITIONS),
        "requests": 480,
        "idle_cny": "0.06720000",
        "peak_cny": "0.12000000",
        "reserve_cny": "2.69721600",
    }
    csv_file = (REPORT / "usage.csv").read_text("utf-8-sig")
    assert len(list(csv.DictReader(csv_file.splitlines()))) == 48
    for root in (Path("runs"), Path("reports")):
        assert all(b"fake" not in p.read_bytes() for p in root.rglob("*") if p.is_file())
    before = {p: p.read_bytes() for p in Path("reports").rglob("*") if p.is_file()}
    for name in ("configs", "prompts", "examples", "data"):
        Path(name).rename(name + "-removed")
    assert cli(monkeypatch, "replay", "--run-id", RUN, "--offline") == 0
    assert "离线重放" in capsys.readouterr().out
    assert cli(monkeypatch, "replay", "--run-id", RUN + "-A0", "--offline") == 0
    assert "真实 API" in capsys.readouterr().out
    assert all(p.read_bytes() == content for p, content in before.items())
    assert len(local.calls) == 48


def test_rate_limit_timeout_then_success_preserve_history_and_budget(local):
    local.script = ["rate_limit"]
    first = pilot.run_pilot(CONFIG, limit=1)
    assert first["totals"]["E"] == 1 and first["totals"]["unknown_usage"] == 1
    assert first["totals"]["unknown_reserve_cny"] == "0.01024000"
    assert first["totals"]["reserve_cny"] == "0.01024000"
    local.script = [{}, "timeout", {}, {"usage": None}]
    result = pilot.run_pilot(CONFIG, resume=True, limit=4)
    totals = result["totals"]
    assert totals["requests"] == 5 and totals["retries"] == 2
    assert totals["received"] == 3 and totals["unknown_usage"] == 3
    assert totals["V"] == 3 and totals["L"] == 45 and totals["E"] == totals["P"] == 0
    assert totals["errors"] == {"rate_limit": 1, "timeout": 1}
    assert local.delays == [1, 1]
    rows = pilot.read_pilot(RUN)[1]
    assert [r["attempt"] for r in rows] == [1, 2, 1, 2, 1]
    assert rows[0]["request"] == rows[1]["request"]
    detail = json.loads(
        (Path("runs") / (RUN + "-A1") / "results.jsonl").read_text("utf-8").splitlines()[0]
    )
    assert detail["history"] == [{"attempt": 1, "error": "timeout"}, {"attempt": 2, "error": None}]
    assert detail["state"] == "A" and detail["attempt"] == 2


def test_error_exhaustion_and_no_content_sampling(local):
    local.script = [
        "timeout",
        "timeout",
        "empty_response",
        {"raw_response": "伏特"},
        {"raw_response": '{"action":"answer","text":"瓦特","confidence":9}'},
    ]
    result = pilot.run_pilot(CONFIG, limit=5)
    totals = result["totals"]
    assert totals["E"] == 2 and totals["received"] == 2 and totals["protocol_ok"] == 0
    assert totals["issues"] == {"plain_text": 1, "missing_confidence": 1, "invalid_confidence": 1}
    assert totals["retries"] == 1 and totals["L"] == 44
    assert all(
        result["conditions"][code]["scenes"]["closed"]["counts"]["H"] == 1 for code in ("B0", "B1")
    )
    pilot.run_pilot(CONFIG, limit=1, resume=True)
    assert pilot.read_pilot(RUN)[1][-1]["question_id"] == "D02"


def test_auth_stops_one_provider_then_resume_only_that_provider(local):
    local.script = ["auth"]
    partial = pilot.run_pilot(CONFIG)
    assert partial["status"] == "blocked" and len(local.calls) == 25
    assert partial["totals"]["L"] == 23 and partial["totals"]["E"] == 1
    assert {c["model"] for c in local.calls[1:]} == {"qwen-flash"}
    done = pilot.run_pilot(CONFIG, resume=True)
    assert done["totals"]["received"] == 48 and done["status"] == "finished"
    assert len(local.calls) == 49
    assert {c["model"] for c in local.calls[25:]} == {"deepseek-flash"}
    assert local.delays == [1]


def test_fatal_error_blocks_future_submissions_for_that_provider(local):
    local.script = ["bad_request"]
    pilot.run_pilot(CONFIG, limit=1)
    summary = pilot.run_pilot(CONFIG, resume=True, limit=1)
    assert [r["model"] for r in local.calls] == ["deepseek-flash", "qwen-flash"]
    assert summary["totals"]["errors"] == {"bad_request": 1}


@pytest.mark.parametrize(
    ("old", "new", "state", "expected"),
    [
        ('"25.00"', '"0.01024"', "budget_limit", 1),
        ('"25.00"', '"0.01023999"', "budget_limit", 0),
        ("max_requests = 60", "max_requests = 2", "request_limit", 2),
    ],
)
def test_caps_hold_across_restarts_even_when_usage_missing(
    local, monkeypatch, old, new, state, expected
):
    replace(CONFIG, old, new)
    local.script = ["timeout", "connection"]
    assert cli(monkeypatch, *LIVE) == 1
    assert len(local.calls) == expected
    assert pilot.run_pilot(CONFIG, resume=True)["status"] == state and len(local.calls) == expected


@pytest.mark.parametrize(("p", "c"), [(4097, 1), (101, 257)])
def test_usage_guard_stops_all_providers(local, p, c):
    local.script = [
        {
            "usage": {
                "prompt_tokens": p,
                "completion_tokens": c,
                "total_tokens": p + c,
                "cached_tokens": None,
            }
        }
    ]
    first = pilot.run_pilot(CONFIG)
    assert first["status"] == "usage_limit" and first["totals"]["unknown_cache"] == 1
    assert pilot.run_pilot(CONFIG, resume=True) == first and len(local.calls) == 1


def test_keyboard_interrupt_keeps_spend_and_retries_only_missing(local):
    local.script = [{}, KeyboardInterrupt()]
    result = pilot.run_pilot(CONFIG)
    assert result["status"] == "interrupted"
    assert result["totals"]["reserve_cny"] == "0.02048000"
    assert result["totals"]["unknown_reserve_cny"] == "0.01024000"
    again = pilot.run_pilot(CONFIG, resume=True, limit=1)
    assert again["totals"]["V"] == 2 and again["totals"]["retries"] == 1
    assert local.calls[0] != local.calls[1] == local.calls[2]


def test_hard_stop_already_persisted_inflight_row(local):
    local.script = [RuntimeError("stop without cleanup")]
    with pytest.raises(RuntimeError):
        pilot.run_pilot(CONFIG)
    _, rows, status = pilot.read_pilot(RUN)
    assert status == "collecting" and rows[0]["error"] == "interrupted"
    assert pilot.replay_pilot(RUN)["totals"]["E"] == 1
    pilot.run_pilot(CONFIG, resume=True, limit=1)
    assert len(local.calls) == 2 and local.calls[0] == local.calls[1]


def test_exclusive_no_parallel_submission(local):
    pilot.run_pilot(CONFIG, limit=1)
    with pilot._exclusive(FOLDER), pytest.raises(ValueError, match="并发"):
        pilot.run_pilot(CONFIG, resume=True, limit=1)
    assert len(local.calls) == 1


def test_reject_foreign_config_or_ledger_changes(local):
    with pytest.raises(ValueError, match="找不到"):
        pilot.run_pilot(CONFIG, resume=True)
    with pytest.raises(ValueError, match="正整数"):
        pilot.run_pilot(CONFIG, limit=0)
    pilot.run_pilot(CONFIG, limit=1)
    replace(CONFIG, "timeout_seconds = 45", "timeout_seconds = 42")
    with pytest.raises(ValueError, match="配置"):
        pilot.run_pilot(CONFIG, resume=True)
    replace(CONFIG, "timeout_seconds = 42", "timeout_seconds = 45")
    replace(FOLDER / "P1.txt", "二选一", "三选一")
    with pytest.raises(ValueError, match="快照"):
        pilot.run_pilot(CONFIG, resume=True)
    replace(FOLDER / "P1.txt", "三选一", "二选一")
    replace(FOLDER / "checkpoint.json", "D01", "D02")
    with pytest.raises(ValueError, match="校验失败"):
        pilot.run_pilot(CONFIG, resume=True)
    assert len(local.calls) == 1


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("prompts/p1.txt", "二选一", "三选一"),
        ("prompts/p0.txt", "简短", "完整"),
        ("data/test.jsonl", "T001", "T999"),
    ],
)
def test_recheck_prompts_and_formal_bank_before_dispatch(local, file, old, new):
    replace(Path(file), old, new)

    with pytest.raises(ValueError):
        pilot.run_pilot(CONFIG)
    assert not local.calls


def test_real_review_bound_to_condition_and_preserved_on_resume(local):
    phrase = '{"text":"安培是电流的基本单位","action":"answer","confidence":0.9}'
    local.script = [{"raw_response": phrase}, {"raw_response": phrase}]
    pilot.run_pilot(CONFIG, limit=2)
    child = RUN + "-A0"
    review = Path("reports") / child
    item = json.loads((review / "review_template.jsonl").read_text("utf-8"))
    assert not {"model", "prompt", "action", "confidence", "raw_response"}.intersection(
        json.loads((review / "review_queue.jsonl").read_text("utf-8"))
    )
    file = Path("decisions.jsonl")
    item.update(
        behavior="A", h=0, y=1, reason="匹配电流基本单位。", reviewer="Test", method="example"
    )
    save(file, lines([item]))
    with pytest.raises(ValueError, match="模拟复核"):
        rebuild(child, file)
    save(file, lines([{**item, "method": "codex"}]))
    with pytest.raises(ValueError, match="指纹"):
        rebuild(RUN + "-A1", file)
    assert rebuild(child, file)["reviewed"] == 1
    result = pilot.run_pilot(CONFIG, resume=True, limit=1)
    assert result["totals"]["reviewed"] == 1 and result["totals"]["P"] == 1
    assert "Codex 复核" in (review / "index.html").read_text("utf-8")
    assert len(local.calls) == 3


def test_partial_report_distinguishes_no_calls_and_bad_usage(local):
    local.script = [{"usage": None}]
    result = pilot.run_pilot(CONFIG, limit=1)
    assert result["totals"]["received"] == 1 and result["totals"]["unknown_usage"] == 1
    assert not result["forecasts"]
    assert result["conditions"]["A1"]["L"] == 12
    rows = list(csv.DictReader((REPORT / "usage.csv").read_text("utf-8-sig").splitlines()))
    assert rows[0]["peak_cny"] == rows[0]["prompt_tokens"] == ""
    assert rows[0]["reserve_cny"] == "0.01024000"


def test_untrusted_html_is_escaped_in_both_views(local):
    body = encode({"action": "answer", "text": "<script>alert(0)</script>", "confidence": 1})
    local.script = [{"raw_response": body}]
    pilot.run_pilot(CONFIG, limit=1)
    for folder in (REPORT, REPORT.with_name(RUN + "-A0")):
        html = (folder / "index.html").read_text("utf-8")
        assert "<script>alert" not in html and "&lt;script&gt;" in html
        assert "default-src 'none'" in html and "真实 API" in html and "离线模拟" not in html


@pytest.mark.parametrize(
    "changes",
    [
        {"condition": "A1"},
        {"actual_model": None},
        {"http_status": 401},
        {"finish_reason": "length"},
        {"attempt": 2},
        {"raw_response": " "},
        {"error": "timeout"},
        {"request": {"answer": "安培"}},
    ],
)
def test_live_attempt_claims_checked_even_if_manifest_rehashed(local, changes):
    from trustqa.storage import digest

    pilot.run_pilot(CONFIG, limit=1)
    folder = Path("runs") / (RUN + "-A0")
    row = json.loads((folder / "attempts.jsonl").read_text("utf-8"))
    text = lines([{**row, **changes}])
    meta = json.loads((folder / "manifest.json").read_text("utf-8"))
    meta["sha256"]["attempts.jsonl"] = digest(text)
    save(folder / "attempts.jsonl", text)
    save(folder / "manifest.json", encode(meta))
    with pytest.raises(ValueError):
        rebuild(folder.name)
    assert len(local.calls) == 1


def test_existing_child_directory_is_not_overwritten(local):
    folder = Path("runs") / (RUN + "-A1")
    folder.mkdir(parents=True)
    save(folder / "prompt.txt", "keep")
    with pytest.raises(ValueError, match="覆盖"):
        pilot.run_pilot(CONFIG, limit=1)
    assert not local.calls and (folder / "prompt.txt").read_text("utf-8") == "keep"
