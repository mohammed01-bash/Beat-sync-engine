"""--auto defaults to --hits kick,snare --subdivide 4; explicit flags and presets win."""

import pytest

from main import parse_args

BASE = ["--audio", "a.wav", "--dry-run"]


def test_auto_turns_on_hits_and_subdivide():
    a = parse_args(BASE + ["--auto"])
    assert a.hit_types == ["kick", "snare"] and a.subdivide == 4
    assert {"hits", "subdivide"} <= a.user_set


def test_without_auto_nothing_changes():
    a = parse_args(BASE)
    assert a.hit_types is None and a.subdivide == 1


@pytest.mark.parametrize("flags, hits, sub", [
    (["--hits", "kick"], ["kick"], 4),
    (["--subdivide", "2"], ["kick", "snare"], 2),
    (["--hits", "off"], None, 4),
    (["--hits", "none", "--subdivide", "1"], None, 1),
])
def test_explicit_flags_win(flags, hits, sub):
    a = parse_args(BASE + ["--auto"] + flags)
    assert a.hit_types == hits and a.subdivide == sub


def test_preset_values_win(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("auto: true\nhits: hat\nsubdivide: 2\n", encoding="utf-8")
    a = parse_args(BASE + ["--preset", str(p)])
    assert a.hit_types == ["hat"] and a.subdivide == 2


def test_min_interval_zero_is_kept_under_auto():
    a = parse_args(BASE + ["--auto", "--min-interval", "0"])
    assert a.min_interval == 0.0 and "min_interval" in a.user_set
