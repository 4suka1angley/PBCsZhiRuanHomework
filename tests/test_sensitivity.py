"""Only post-hoc sensitivity scenarios. No entry point to collection or adjudication."""

import shutil

import pytest

from analysis.phase5_sensitivity import ROOT, ranges, read_inputs, summarize, variants


def test_alternate_interpretations_do_not_change_primary_data():
    scenes, base = read_inputs()
    before = base.copy()
    changes = list(variants())
    assert len(changes) == 96 and changes[0] == {}
    assert len({tuple(sorted(d.items())) for d in changes}) == 96
    assert len({qid for change in changes for _, qid in change}) == 8
    assert all(key in base and v != base[key] for d in changes for key, v in d.items())
    runs = [summarize(scenes, base | d) for d in changes]
    assert base == before
    assert runs[0]["grounded"]["A0"]["H/A"] == 3 / 41
    assert ranges(runs, "closed", "Y") == {
        "A0→A1": (-1, 2),
        "B0→B1": (1, 2),
        "B0→A0": (10, 16),
        "B1→A1": (10, 15),
    }
    assert ranges(runs, "grounded", "Y") == {
        "A0→A1": (-3, -3),
        "B0→B1": (-1, -1),
        "B0→A0": (26, 27),
        "B1→A1": (24, 25),
    }
    for scene in ("closed", "grounded"):
        for pair, span in ranges(runs, scene, "H/A").items():
            if pair in ("B0→A0", "B1→A1"):
                assert max(span) < 0


def test_archived_decision_tampering_stops_sensitivity_report(tmp_path):
    copy = tmp_path / "evidence"
    shutil.copytree(ROOT, copy)
    path = copy / "A0.reviews.jsonl"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="归档文件"):
        read_inputs(copy)
