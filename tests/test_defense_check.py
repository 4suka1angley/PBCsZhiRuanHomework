import shutil
from decimal import Decimal

import pytest

from analysis.defense_check import ROOT, calibration, explain, load


def test_defense_arithmetic_from_archive(capsys):
    explain()
    text = capsys.readouterr().out
    assert "T010、T020、T027、T042、T093、T109" in text
    assert "自报 abstain，置信度 95%" in text
    assert "|54.87 - 27| / 57 = 0.4889" in text
    assert "应拒题贡献 16，应答题贡献 11" in text
    assert "0.5262" in text


def test_bins_include_one_and_do_not_cancel_between_bins():
    assert calibration([]) == (None, None)
    rows = [
        {"p": Decimal("0.2"), "y": 0},
        {"p": Decimal("0.8"), "y": 1},
        {"p": Decimal("1"), "y": 1},
    ]
    assert calibration(rows) == (Decimal(".4") / 3, Decimal(".08") / 3)


@pytest.mark.parametrize("name", ["questions.jsonl", "checkpoint.json", "A1.reviews.jsonl"])
def test_defense_read_only_check_rejects_changed_input(tmp_path, name):
    archive = tmp_path / "archive"
    shutil.copytree(ROOT, archive)
    with (archive / name).open("ab") as file:
        file.write(b"\n")
    with pytest.raises(ValueError, match="归档不符"):
        load(archive)
