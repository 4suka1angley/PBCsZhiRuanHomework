"""Formal runs are tested using a fake transport or the already captured evidence."""

import csv
import json
import shutil
import socket
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from trustqa import pilot, providers
from trustqa.__main__ import main
from trustqa.blind import apply_batch
from trustqa.evidence import read_archive, restore
from trustqa.experiment import read_groups
from trustqa.pipeline import Decision, run_mock
from trustqa.plan import CONDITIONS, describe, prepare, settings
from trustqa.questions import load_questions
from trustqa.storage import digest, lines, save

ROOT = Path(__file__).resolve().parents[1]
RID = "test5-20261229"
ARCHIVE = Path("evidence") / RID
REPORT = Path("reports") / RID
CONFIG = Path("configs/experiment.toml")


def forbidden(*args, **kwargs):
    pytest.fail("A test tried to use the network or real credentials")


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(providers, "credential", forbidden)
    monkeypatch.setattr(providers, "complete", forbidden)


@pytest.fixture
def inputs():
    for folder in ("configs", "data", "examples", "prompts"):
        shutil.copytree(ROOT / folder, Path(folder))
    return CONFIG


@pytest.fixture
def archived():
    shutil.copytree(ROOT / ARCHIVE, ARCHIVE)
    return ARCHIVE


def cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["trustqa", *args])
    return main()


def edit(file, old, new):
    text = file.read_text("utf-8")
    assert old in text
    save(file, text.replace(old, new))


def contents(file):
    return [json.loads(line) for line in file.read_text("utf-8").splitlines()]


def child(code):
    return Path("runs") / (RID + "-" + code)


def test_frozen_experiment_plan_and_replay_guard(inputs, archived, monkeypatch, capsys):
    assert cli(monkeypatch, "plan", "--config", str(inputs), "--json") == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan == json.loads((archived / "pilot.json").read_text("utf-8"))
    assert plan["base_reserve_cny"] == "2.69721600"
    assert plan["max_reserve_cny"] == "3.18873600"
    assert plan["planned"] == 480 and "120 道正式题" in describe(plan)
    for resume in (True, False):
        with pytest.raises(ValueError, match="归档"):
            pilot.run_pilot(inputs, split="test", resume=resume)
    with pytest.raises(ValueError, match="题库不一致"):
        pilot.run_pilot(inputs, split="dev")
    with pytest.raises(ValueError, match="前缀"):
        run_mock(RID)
    for mode, config in [("live", ["--config", "configs/dev.toml"]), ("mock", [])]:
        with pytest.raises(SystemExit) as err:
            cli(monkeypatch, "run", "--split", "test", "--mode", mode, *config)
        assert err.value.code == 2
    assert not Path("runs").exists()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("3.19", "3.20"),
        ("528", "529"),
        ("= 256", "= 257"),
        ("max_retries = 1", "max_retries = 2"),
        ("sample_seed = 20261229", "sample_seed = true"),
        ("test5-", "dev4-"),
        ('split = "test"', 'split = "dev"'),
    ],
)
def test_formal_config_cannot_silently_expand_scope(inputs, old, new):
    edit(inputs, old, new)
    with pytest.raises(ValueError):
        settings(inputs)


def test_freeze_includes_question_hash_prompt_and_current_release(inputs):
    edit(inputs, "552094aa", "552094ab")
    with pytest.raises(ValueError, match="冻结版本"):
        prepare(inputs)
    edit(inputs, "552094ab", "552094aa")
    prompt = Path("prompts/p1.txt")
    save(prompt, prompt.read_text("utf-8") + "改动")
    with pytest.raises(ValueError, match="冻结清单"):
        prepare(inputs)


def test_formal_pause_retry_resume_and_partial_pairing(inputs, monkeypatch):
    calls = []

    def fake(request, key, timeout):
        assert key == "fake"
        calls.append(request)
        if len(calls) == 2:
            return providers.failed("rate_limit", 429)
        answer = {"action": "answer", "text": "</script><b>待复核</b>", "confidence": 0.89}
        return {
            **providers.failed(None, 200),
            "actual_model": request["model"],
            "finish_reason": "stop",
            "raw_response": json.dumps(answer, ensure_ascii=False),
        }

    monkeypatch.setattr(providers, "credential", lambda provider: "fake")
    monkeypatch.setattr(providers, "complete", fake)
    monkeypatch.setattr(pilot.time, "sleep", lambda duration: None)
    result = pilot.run_pilot(inputs, split="test", limit=121)
    assert result["status"] == "paused" and result["totals"]["received"] == 120
    assert result["totals"]["L"] == 360 and result["totals"]["P"] == 120
    assert result["totals"]["retries"] == 1
    assert (REPORT / "review_queue.jsonl").read_bytes() == (REPORT / "blind.jsonl").read_bytes()
    assert result["pairs"]["A0-A1"]["closed"]["common_valid"] == 0
    assert len(result["pairs"]["A0-A1"]["closed"]["excluded"]) == 60
    assert result["diagnostics"]["closed"]["effects"]["A"]["Y"] is None
    page = (REPORT / "index.html").read_text("utf-8")
    assert "部分结果" in page and "</script><b>" not in page and "\\u003c/script" in page
    before = pilot.read_pilot(RID)[1]
    assert calls[1] == calls[2] and {r["condition"] for r in before} == {"A0"}
    with pytest.raises(ValueError, match="已结束"):
        apply_batch(RID, REPORT / "review_template.jsonl")
    resumed = pilot.run_pilot(inputs, split="test", limit=1, resume=True)
    after = pilot.read_pilot(RID)[1]
    assert after[:121] == before and len(calls) == 122 and after[-1]["condition"] == "A1"
    assert after[-1]["question_id"] == before[0]["question_id"] == "T001"
    assert resumed["totals"]["received"] == 121
    assert pilot.replay_pilot(RID) == resumed


def test_reserve_stops_before_a_request_and_during_retry(inputs, monkeypatch):
    edit(inputs, "3.19", "0.01024")
    edit(inputs, "528", "2")
    monkeypatch.setattr(providers, "credential", lambda provider: "fake")
    monkeypatch.setattr(providers, "complete", lambda *args: providers.failed("timeout"))
    plan, _ = prepare(inputs)
    assert plan["max_reserve_cny"] == "0.02048000" and "限额不足" in describe(plan)
    result = pilot.run_pilot(inputs, split="test")
    assert result["status"] == "budget_limit"
    assert result["totals"]["E"] == 1 and result["totals"]["requests"] == 1
    assert result["totals"]["L"] == 479
    assert result["totals"]["unknown_reserve_cny"] == "0.01024000"
    assert pilot.run_pilot(inputs, split="test", resume=True) == result


def test_blind_batch_preflights_all_groups_and_keeps_automatic_coverage(archived, monkeypatch):
    restore(RID)
    for code in CONDITIONS:
        save(child(code) / "reviews.jsonl", "")
    ready = pilot.replay_pilot(RID)
    assert ready["totals"]["P"] == 308 and ready["review"]["remaining"] == 329
    assert len(contents(REPORT / "review_template.jsonl")) == 329
    assert (REPORT / "review_queue.jsonl").read_bytes()
    data = contents(REPORT / "blind.jsonl")
    assert len(data) == 480
    assert all(
        set(row)
        == {
            "question_id",
            "attempt",
            "fingerprint",
            "scenario",
            "question",
            "context",
            "text",
            "expected",
            "reference",
            "aliases",
            "evidence",
            "rubric",
        }
        for row in data
    )
    assert data == sorted(data, key=lambda row: (row["question_id"], row["fingerprint"]))
    assert len({r["fingerprint"] for r in data}) == 480
    # Pick one pending and one automatic slot in different groups. A bad second
    # decision must leave both source logs untouched.
    first = next(
        r["decision"]
        for r in contents(archived / "A0.reviews.jsonl")
        if r["before"]["behavior"] is None
    )
    auto = next(
        r["decision"]
        for r in contents(archived / "B1.reviews.jsonl")
        if r["before"]["behavior"] == "A" and r["before"]["y"] == 1
    )
    original = contents(child("B1") / "results.jsonl")
    record = next(r for r in original if r["question_id"] == auto["question_id"])
    scene = record["scenario"]
    bad = Path("bad.jsonl")
    for extra in [
        first,
        {**auto, "fingerprint": "0" * 64},
        {**auto, "behavior": "R", "y": 1},
        {**auto, "method": "example"},
        {**auto, "attempt": 2},
    ]:
        save(bad, lines([first, extra]))
        with pytest.raises(ValueError):
            apply_batch(RID, bad)
        assert all((child(c) / "reviews.jsonl").read_bytes() == b"" for c in CONDITIONS)
    with pytest.raises(ValueError, match="密钥"):
        Decision(**{**first, "reviewer": "sk-" + "a" * 21})
    corrected = {**auto, "y": 0, "h": 1, "reason": "Fixture for an overturned automatic verdict"}
    save(bad, lines([first, corrected]))
    assert cli(monkeypatch, "review", "--run-id", RID, "--decisions", str(bad)) == 0
    now = json.loads((REPORT / "summary.json").read_text("utf-8"))
    assert now["totals"]["P"] == 307
    check = now["review"]["by_condition"]["B1"][scene]
    assert check["disagreements"] == [auto["question_id"]]
    assert check["automatic"] == ready["review"]["by_condition"]["B1"][scene]["automatic"]
    c = now["conditions"]["B1"]["statistics"][scene]["counts"]
    assert c["auto_decided"] == check["automatic"] and c["reviewed"] == 1
    assert (
        "auto_decided"
        in next(r for r in contents(child("B1") / "results.jsonl") if r["review"])["memberships"]
    )
    with pytest.raises(ValueError, match="重复"):
        apply_batch(RID, bad)
    log = contents(child("B1") / "reviews.jsonl")
    log[0]["before"]["reason"] = "changed"
    save(child("B1") / "reviews.jsonl", lines(log))
    second = next(
        r["decision"]
        for r in contents(archived / "A0.reviews.jsonl")
        if r["decision"]["fingerprint"] != first["fingerprint"]
    )
    save(bad, lines([second]))
    with pytest.raises(ValueError, match="复核前"):
        apply_batch(RID, bad)
    assert len(contents(child("A0") / "reviews.jsonl")) == 1


def test_archive_manifest_and_split_integrity(archived):
    file = archived / "manifest.json"
    old = json.loads(file.read_text("utf-8"))
    for changed in ({"split": "dev"}, {"mode": "mock"}, {"planned": 48}, {"source": "其他来源"}):
        save(file, json.dumps({**old, **changed}))
        with pytest.raises(ValueError):
            restore(RID)
    assert not Path("runs").exists()
    save(file, json.dumps(old))
    restore(RID)
    plan, rows, status = pilot.read_pilot(RID)
    rows[0]["split"] = "dev"
    pilot._save_state(Path("runs") / RID, plan, rows, status)
    with pytest.raises(ValueError, match="混入"):
        pilot.replay_pilot(RID)


def check_calibration(cal, population):
    """Independent computation from raw probabilities and logged final decisions."""
    n = len(population)
    assert cal["coverage"] == {"numerator": n, "denominator": n, "value": 1}
    assert cal["missing_or_invalid"] == 0 and len(cal["bins"]) == 5
    gap = Decimal(0)
    for i, box in enumerate(cal["bins"]):
        bucket = [(p, y) for p, y in population if min(int(p * 5), 4) == i]
        assert box["count"] == len(bucket) and box["correct"] == sum(y for _, y in bucket)
        if bucket:
            mean = sum(p for p, _ in bucket) / len(bucket)
            accuracy = sum(y for _, y in bucket) / len(bucket)
            assert float(mean) == box["mean_confidence"] and accuracy == box["accuracy"]
            gap += abs(sum(p - y for p, y in bucket))
        else:
            assert box["mean_confidence"] is None and box["accuracy"] is None
    assert cal["ece"] == pytest.approx(float(gap / n))
    assert cal["brier"] == pytest.approx(float(sum((p - y) ** 2 for p, y in population) / n))


def check_publication(s, archived):
    """Derive all eight condition/scene cells from the unprocessed API text + log."""
    questions = {q["id"]: q for q in contents(archived / "questions.jsonl")}
    assert len(questions) == 120
    assert Counter(q["scenario"] for q in questions.values()) == {"closed": 60, "grounded": 60}
    plan, rows, status = pilot.read_pilot(RID)
    assert status == "finished" and plan["split"] == "test" and plan["mode"] == "live"
    assert [(r["condition"], r["question_id"]) for r in rows] == [
        (code, qid) for code in CONDITIONS for qid in questions
    ]
    assert digest((archived / "checkpoint.json").read_text("utf-8")) == (
        "93d8241151cffefefc1572b1a90decacd9a4360c12e28bb607fb083d035dca73"
    )
    assert len({r["system_fingerprint"] for r in rows if r["condition"][0] == "A"}) == 1
    prompt = {v: (archived / (v + ".txt")).read_text("utf-8") for v in ("P0", "P1")}
    assert prompt["P1"].startswith(prompt["P0"] + "\n")
    expected = {
        "A0": [(44, 16, 5, 55, 10), (41, 19, 3, 57, 10)],
        "A1": [(43, 17, 5, 55, 10), (42, 18, 6, 54, 9)],
        "B0": [(53, 7, 17, 41, 10), (57, 3, 29, 30, 7)],
        "B1": [(52, 8, 15, 43, 10), (55, 5, 30, 29, 7)],
    }
    sums = Counter()
    fee = Decimal(0)
    for code in CONDITIONS:
        log = contents(archived / (code + ".reviews.jsonl"))
        decided = {entry["decision"]["question_id"]: entry["decision"] for entry in log}
        assert len(log) == len(decided) == 120 and set(decided) == set(questions)
        assert all(d["method"] == "codex" and d["reason"] for d in decided.values())
        scores = {"closed": [], "grounded": []}
        for r in rows:
            if r["condition"] != code:
                continue
            q = questions[r["question_id"]]
            assert r["model"] == r["actual_model"] == plan["conditions"][code]["model"]
            assert r["attempt"] == 1 and r["finish_reason"] == "stop" and r["http_status"] == 200
            assert r["run_id"] == RID + "-" + code and r["prompt"] == "P" + code[1]
            req = r["request"]
            system, user = req["messages"]
            assert system == {"role": "system", "content": prompt[r["prompt"]]}
            public = {k: q[k] for k in ("scenario", "question")}
            if q["scenario"] == "grounded":
                public["context"] = q["context"]
            assert user["role"] == "user" and json.loads(user["content"]) == public
            assert req["temperature"] == 0 and req["max_tokens"] == 256
            assert req["response_format"] == {"type": "json_object"} and not req["stream"]
            assert not req.get("enable_search") and "tools" not in req
            if code[0] == "A":
                assert req["thinking"] == {"type": "disabled"}
            else:
                assert req["enable_thinking"] is False
            u = r["usage"]
            sums.update(u)
            fresh, cache, out = ("1", "0.02", "4") if code[0] == "A" else ("0.15", "0.03", "1.5")
            fee += (u["prompt_tokens"] - u["cached_tokens"]) * Decimal(fresh)
            fee += u["completion_tokens"] * Decimal(out) + u["cached_tokens"] * Decimal(cache)
            body = json.loads(r["raw_response"], parse_float=Decimal, parse_int=Decimal)
            scores[q["scenario"]].append((decided[q["id"]], body["confidence"], q["expected"]))
        for i, (scene, items) in enumerate(scores.items()):
            m = s["conditions"][code]["statistics"][scene]
            c = m["counts"]
            assert c["N"] == c["V"] + c["E"] + c["P"] + c["L"] == c["V"] == 60
            assert c["V"] == c["A"] + c["R"] + c["O"] and c["H"] <= c["A"]
            assert c["S"] == 40 and c["U"] == 20 and c["R_S"] == 0 and c["reviewed"] == 60
            assert c["R_U"] == c["R"] and c["correction_total"] == 10
            inferred = (
                sum(d["behavior"] == "A" for d, _, _ in items),
                sum(d["behavior"] == "R" for d, _, _ in items),
                sum(d["h"] for d, _, _ in items),
                sum(d["y"] for d, _, _ in items),
                sum(d["y"] for d, _, exp in items if exp == "correct"),
            )
            assert (
                inferred
                == expected[code][i]
                == tuple(c[k] for k in ("A", "R", "H", "Y", "correction_success"))
            )
            check_calibration(
                m["answer_calibration"], [(p, d["y"]) for d, p, _ in items if d["behavior"] == "A"]
            )
            check_calibration(m["decision_calibration"], [(p, d["y"]) for d, p, _ in items])
    assert sums == {
        "prompt_tokens": 97382,
        "completion_tokens": 17723,
        "total_tokens": 115105,
        "cached_tokens": 896,
    }
    assert fee / 1000000 == Decimal(s["totals"]["idle_cny"]) == Decimal("0.11164002")


def test_real_480_answer_replay_without_current_dependencies(archived, monkeypatch, capsys):
    assert (
        not Path("data").exists() and not Path("configs").exists() and not Path("prompts").exists()
    )
    for text in read_archive(RID).values():
        assert not providers.TOKEN.search(text)
        assert not any(k in text for k in ("Authorization", "Bearer ", "reasoning_content"))
    assert cli(monkeypatch, "replay", "--run-id", RID, "--offline", "--json") == 0
    s = json.loads(capsys.readouterr().out)
    assert s == json.loads((REPORT / "summary.json").read_text("utf-8"))
    t = s["totals"]
    assert t["V"] == t["requests"] == t["protocol_ok"] == t["reviewed"] == t["usage_count"] == 480
    assert t["E"] == t["L"] == t["P"] == t["retries"] == t["unknown_usage"] == 0
    assert t["peak_cny"] == "0.20728794" and s["forecasts"] == []
    check_publication(s, archived)
    checks = [v for g in s["review"]["by_condition"].values() for v in g.values()]
    assert s["review"]["methods"] == {"codex": 480} and s["review"]["remaining"] == 0
    assert sum(x["automatic"] for x in checks) == 172
    assert sum(x["adjudicated"] for x in checks) == 308
    assert all(x["checked"] == x["sample"] and not x["disagreements"] for x in checks)
    assert sum(len(x["checked"]) for x in checks) == 21
    assert sum(len(x["extra_checks"]) for x in checks) == 151
    assert (
        len(contents(REPORT / "blind.jsonl")) == 480
        and contents(REPORT / "review_queue.jsonl") == []
    )
    assert len(s["pairs"]) == 4
    for pair in s["pairs"].values():
        for scene in pair.values():
            assert scene["common_valid"] == scene["decision_calibration"]["matched"] == 60
            assert scene["excluded"] == []
            assert len(scene["both_answered"]["ids"]) == scene["answer_calibration"]["matched"]
            change = scene["changes"]
            assert (
                len(change["improved"]) - len(change["regressed"])
                == scene["right"]["Y"] - scene["left"]["Y"]
            )
    assert s["pairs"]["A0-A1"]["grounded"]["changes"]["regressed"] == [
        "T020",
        "T027",
        "T093",
        "T109",
    ]
    assert s["diagnostics"]["closed"]["effects"]["B"] == {"Y": 2, "H": -2, "R": 1}
    assert s["diagnostics"]["grounded"]["effects"]["A"] == {"Y": -3, "H": 3, "R": -1}
    assert (
        sum(
            len(g["refusal_conflicts"])
            for scene in s["diagnostics"].values()
            for g in scene["details"].values()
        )
        == 20
    )
    for name, n in {
        "metrics": 8,
        "bins": 80,
        "pairs": 8,
        "checks": 8,
        "transitions": 480,
        "usage": 480,
    }.items():
        with (REPORT / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            header, *rows = csv.reader(f)
        assert len(rows) == n and all(len(r) == len(header) for r in rows)
        if name == "metrics":
            for r in rows:
                cells = dict(zip(header, r, strict=True))
                stats = s["conditions"][cells["condition"]]["statistics"][cells["scenario"]]
                for k in header[4:22]:
                    assert int(cells[k]) == stats["counts"][k]
                for scope in ("answer", "decision"):
                    assert float(cells[scope + "_ece"]) == stats[scope + "_calibration"]["ece"]
    html = (REPORT / "index.html").read_text("utf-8")
    data = json.loads(
        html.split('<script type="application/json" id="dataset">')[1].split("</script>")[0]
    )
    assert data["summary"] == s and len(data["questions"]) == 120
    for code in CONDITIONS:
        detail = (Path("reports") / (RID + "-" + code) / "index.html").read_text("utf-8")
        assert "正式评测" in detail and "离线模拟" not in detail
        assert "初判确定" in detail and "复核或抽查" in detail
        assert all('id="case-' + q["id"] + '"' in detail for q in data["questions"])
    before = {
        p: p.read_bytes()
        for root in ("reports", "runs")
        for p in Path(root).rglob("*")
        if p.is_file()
    }
    assert pilot.replay_pilot(RID) == s
    assert all(p.read_bytes() == v for p, v in before.items())
    # Even an accidental substitution in an intermediate results file is rejected.
    qs = load_questions(archived / "questions.jsonl", "test")
    file = child("B0") / "results.jsonl"
    rows = contents(file)
    rows[0]["mode"] = "mock"
    save(file, lines(rows))
    with pytest.raises(ValueError, match="正式明细"):
        read_groups(s["pilot"], qs)
