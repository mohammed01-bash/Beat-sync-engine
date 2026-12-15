"""tools/adaptive_report.py: parsing --debug logs and scoring against a reference."""

import numpy as np
import pytest

from main import format_debug_table
from src.adaptive import format_section_table, plan_density
from tools import adaptive_report as ar


def _row(t, kept, sub=0, snap=None, lead=None, reason=""):
    return {"time": t, "gap": 0.1, "level_db": -3.0, "onset": 0.5, "bass": 0.1, "kept": kept,
            "reason": reason, "downbeat": False, "sub": sub, "snap_ms": snap, "strength": 0.5, "lead": lead}


def _log():
    rows = [_row(0.9333, True, snap=10.0, lead=2), _row(1.25, False, sub=1, reason="weak"),
            _row(1.4333, True, sub=1, snap=-20.0, lead=2), _row(2.0, True, snap=0.0, lead=0)]
    plan = plan_density([{"start": 0.0, "end": 1.2, "label": "intro"}, {"start": 1.2, "end": 3.0, "label": "drop"}],
                        [-20.0, -10.0], 100.0)
    return format_debug_table(rows) + "\n" + format_section_table(plan, "librosa") + "\nCuts (3): x\n"


def test_kept_cuts_recover_hit_and_grid_times():
    cuts = ar.kept_cuts(_log(), fps=30)
    assert [c["final"] for c in cuts] == [0.933, 1.433, 2.0]
    assert [round(c["hit"], 3) for c in cuts] == [1.0, 1.5, 2.0]
    assert [round(c["grid"], 3) for c in cuts] == [0.99, 1.52, 2.0]
    assert [c["sub"] for c in cuts] == [False, True, False]


def test_sections_and_per_section_counts():
    secs = ar.sections(_log())
    assert [(s["start"], s["end"], s["label"]) for s in secs] == [(0.0, 1.2, "intro"), (1.2, 3.0, "drop")]
    s = ar.summarize("unused.wav", _log(), hits=np.array([1.0, 1.51]))
    assert [n for _, n in s["per_section"]] == [1, 2]
    assert s["no_hit"] == [2.0] and s["subs"] == 1


def test_agreement_precision_recall():
    a = ar.agreement([1.0, 2.01, 3.5], [1.0, 2.0, 3.0, 4.0], window=0.03)
    assert a["matched"] == 2 and a["precision"] == pytest.approx(2 / 3) and a["recall"] == 0.5
    assert ar.agreement([], [1.0])["f"] == 0.0


def test_no_hit_window():
    assert ar.no_hit([1.0, 2.0, 3.0], np.array([1.019, 2.03])) == [2.0, 3.0]
    assert ar.no_hit([1.0], np.zeros(0)) == [1.0]


def test_reference_scoring_removes_its_offset():
    ref = format_debug_table([_row(0.95, True), _row(1.95, True)])
    s = ar.summarize("unused.wav", _log(), ref_text=ref, ref_offset=-0.05, hits=np.array([1.0, 2.0]))
    assert s["vs_ref_grid"]["matched"] == 2 and s["ref_cuts"] == 2
    assert s["ref_no_hit"] == []
    assert "vs reference, selection" in ar.format_summary("x", s)
