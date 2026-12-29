import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from trustqa.__main__ import main


def cli(monkeypatch, capsys, *args, expected=0):
    monkeypatch.setattr(sys, "argv", ["trustqa", *map(str, args)])
    assert main() == expected
    return capsys.readouterr()


def test_cli_examples_use_utf8_even_on_windows():
    result = subprocess.run(
        [sys.executable, "-m", "trustqa", "stats", "--split", "example"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    assert "模拟手算样例，非模型实测" in result.stdout
    assert "闭卷知识" in result.stdout and "给定资料" in result.stdout
    assert "1/3  33.33%" in result.stdout
    assert "ECE 0.1333" in result.stdout and "ECE 0.9500" in result.stdout
    assert result.stderr == ""


def test_cli_json_counts(monkeypatch, capsys):
    console = cli(monkeypatch, capsys, "stats", "--split", "example")
    assert "运行条件 example / mock / handcalc / 1" in console.out
    response = cli(monkeypatch, capsys, "stats", "--split", "example", "--json")
    data = json.loads(response.out)
    assert data["split"] == "example"
    assert data["condition"] == {
        "run_id": "example",
        "model": "mock",
        "prompt": "handcalc",
        "repeat": 1,
    }
    assert data["statistics"]["grounded"]["counts"]["H"] == 2
    assert len(data["statistics"]["closed"]["answer_calibration"]["bins"]) == 5


def test_cli_validate_checks_neighbor_and_explains_missing_peer(
    quota_rows, write_rows, monkeypatch, capsys
):
    path = write_rows(quota_rows("test"), "test.jsonl")
    args = ("validate", "--split", "test", "--input", path)
    assert "未执行" in cli(monkeypatch, capsys, *args).out
    dev = quota_rows("dev")
    peer = write_rows(dev, "dev.jsonl")
    report = json.loads(cli(monkeypatch, capsys, *args, "--json").out)
    assert report["checked_against"] == str(peer)
    assert report["distribution"]["total"] == 120
    dev[0] = replace(dev[0], family_id="test-0")
    write_rows(dev, "dev.jsonl")
    response = cli(monkeypatch, capsys, *args, "--against", peer, expected=1)
    assert "跨集family_id重合" in response.err
    assert response.out == ""


def test_cli_unstarted_has_no_fabricated_scores(questions, write_rows, monkeypatch, capsys):
    args = (
        "stats",
        "--split",
        "example",
        "--input",
        write_rows(questions),
        "--attempts",
        write_rows([], "empty.jsonl"),
    )
    assert "N/A" in cli(monkeypatch, capsys, *args).out
    report = json.loads(cli(monkeypatch, capsys, *args, "--json").out)
    assert report["condition"] is None
    scene = report["statistics"]["closed"]
    assert scene["counts"]["L"] == 4
    assert scene["rates"]["accuracy"]["value"] is None
    assert scene["answer_calibration"]["ece"] is None


@pytest.mark.parametrize(
    ("command", "flag", "message"),
    [
        ("stats", None, "--attempts"),
        ("validate", "--against", "不参与"),
    ],
)
def test_bad_cli_inputs_are_errors(
    questions, write_rows, monkeypatch, capsys, command, flag, message
):
    path = write_rows(questions)
    args = ["--input", path]
    if flag:
        args.extend([flag, path])
    response = cli(monkeypatch, capsys, command, "--split", "example", *args, expected=1)
    assert message in response.err
    assert response.out == ""


def test_missing_file_is_not_a_success(monkeypatch, capsys, tmp_path):
    path = tmp_path / "missing.jsonl"
    result = cli(monkeypatch, capsys, "validate", "--split", "test", "--input", path, expected=1)
    assert "missing.jsonl" in result.err and "Traceback" not in result.err


def test_cli_marks_partial_statistics(questions, attempts, write_rows, monkeypatch, capsys):
    failed = replace(
        attempts[0],
        text=None,
        error="timeout",
        behavior=None,
        y=None,
        h=None,
        auto_decided=None,
        confidence=None,
    )
    response = cli(
        monkeypatch,
        capsys,
        "stats",
        "--split",
        "example",
        "--input",
        write_rows(questions),
        "--attempts",
        write_rows([failed], "attempts.jsonl"),
    )
    assert "暂定结果" in response.out
    assert "最终失败原因 timeout 1" in response.out
    assert "E=1  P=0  L=3" in response.out
    assert "总体拒答率 0/0  N/A" in response.out
