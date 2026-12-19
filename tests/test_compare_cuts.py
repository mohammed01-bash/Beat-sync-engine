"""tools/compare_cuts.py helpers."""

import numpy as np
import pytest

from tools import compare_cuts as cc

def test_match_is_one_to_one_closest_first():
    pairs, extra, missed = cc.match([1.0, 2.0, 3.0], [1.04, 1.01, 2.2, 3.05], 0.05)
    assert pairs == [(0, 1), (2, 3)] and extra == [0, 2] and missed == [1]
    assert cc.match([], [1.0], 0.05) == ([], [0], [])


def test_prf():
    assert cc.prf(31, 31, 47) == pytest.approx({"precision": 1.0, "recall": 31 / 47, "f1": 62 / 78})
    assert cc.prf(0, 0, 5) == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


def test_kept_hits_remove_lead_and_offset():
    an = {"fps": 30, "debug": [
        {"time": 0.9, "kept": True, "lead": 2, "snap_ms": 10.0},
        {"time": 1.5, "kept": False, "reason": "no hit"},
        {"time": 2.0, "kept": True}]}
    cuts = cc.kept_hits(an, -0.05)
    assert [round(c["hit"], 4) for c in cuts] == [round(0.9 + 2 / 30 + 0.05, 4), 2.05]
    assert round(cuts[0]["grid"], 4) == round(cuts[0]["hit"] - 0.01, 4)


def test_position_names():
    f = cc.Features.__new__(cc.Features)
    f.beats, f.downbeats, f.period = np.array([1.0, 2.0, 3.0]), np.array([1.0]), 1.0
    assert [f.position(t) for t in (1.0, 1.25, 1.5, 1.74, 2.0, 2.98, 0.2)] == ["DB", "+1", "+2", "+3", "B", "B", "pre"]
