"""--subdivide: evenly spaced points between consecutive tracked beats."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from main import parse_args
from src import auto_settings as auto
from src.audio_analyzer import _subdivide, analyze_beats

SR = 22050
BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def _clicks(path, times, seconds=8.0):
    """Write a track with a short loud click at each time (silence elsewhere)."""
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    click = np.sin(2 * np.pi * 1000 * np.arange(int(0.02 * SR)) / SR) * np.hanning(int(0.02 * SR))
    for t in times:
        i = int(t * SR)
        y[i:i + click.size] += click.astype(np.float32)
    sf.write(str(path), y, SR)
    return str(path)


def _beats(times, tracker="beatthis"):
    return {"bpm": 60.0, "beats": list(times), "downbeats": [], "tracker": tracker}


BEATS = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]


@pytest.fixture(scope="module")
def song(tmp_path_factory):
    # Clicks on every half second: 8th notes under a 60 BPM tracked beat.
    return _clicks(tmp_path_factory.mktemp("sub") / "s.wav", np.arange(0.5, 7.5, 0.5))


def _interior(result):
    return result["cut_points"][1:-1]


# ---- _subdivide ---------------------------------------------------------------------------------

def test_subdivide_one_is_identity():
    t = np.array([0.5, 1.0, 1.7])
    grid, sub = _subdivide(t, 1)
    assert grid.tolist() == t.tolist() and sub.tolist() == [0, 0, 0]


def test_subdivide_two_inserts_midpoints_of_uneven_spans():
    grid, sub = _subdivide(np.array([1.0, 2.0, 2.6]), 2)
    assert grid == pytest.approx([1.0, 1.5, 2.0, 2.3, 2.6])
    assert sub.tolist() == [0, 1, 0, 1, 0]


def test_subdivide_four_inserts_three_points_per_beat():
    grid, sub = _subdivide(np.array([0.0, 1.0, 2.0]), 4)
    assert grid == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0])
    assert sub.tolist() == [0, 1, 2, 3, 0, 1, 2, 3, 0]


@pytest.mark.parametrize("times", [[], [3.0]])
def test_subdivide_fewer_than_two_beats_unchanged(times):
    grid, sub = _subdivide(np.array(times, dtype=float), 4)
    assert grid.tolist() == times and sub.tolist() == [0] * len(times)


# ---- analyze_beats ------------------------------------------------------------------------------

@pytest.mark.parametrize("tracker", ["beatthis", "madmom"])
def test_subdivide_two_adds_eighth_notes_for_neural_trackers(song, tracker):
    r = analyze_beats(song, beats=_beats(BEATS, tracker), subdivide=2, debug=True)
    assert _interior(r) == pytest.approx(np.arange(1.0, 6.01, 0.5))
    assert r["subdivide"] == 2 and r["beats"] == BEATS  # tracked beats are reported unchanged
    subs = {round(row["time"], 3): row["sub"] for row in r["debug"]}
    assert subs[1.0] == 0 and subs[1.5] == 1 and subs[6.0] == 0


def test_subdivide_four_with_librosa_tracker(tmp_path):
    path = _clicks(tmp_path / "c.wav", np.arange(0.0, 7.9, 0.5), seconds=8.0)
    base = analyze_beats(path, debug=True)
    r = analyze_beats(path, subdivide=4, debug=True)
    n = len(base["beats"])
    assert len(r["debug"]) == 4 * (n - 1) + 1
    assert r["beats"] == base["beats"]
    assert sorted({row["sub"] for row in r["debug"]}) == [0, 1, 2, 3]


def test_subdivide_default_changes_nothing(song):
    plain = analyze_beats(song, beats=_beats(BEATS), debug=True)
    one = analyze_beats(song, beats=_beats(BEATS), debug=True, subdivide=1)
    assert plain == one
    assert "subdivide" not in plain and all("sub" not in row for row in plain["debug"])
    assert _interior(plain) == pytest.approx(BEATS)


def test_subdivided_points_pass_the_level_gate(tmp_path):
    # Clicks only on the tracked beats: the inserted midpoints are silent.
    path = _clicks(tmp_path / "q.wav", BEATS)
    r = analyze_beats(path, beats=_beats(BEATS), subdivide=2, min_level_db=-20.0, debug=True)
    assert _interior(r) == pytest.approx(BEATS)
    mids = [row for row in r["debug"] if row["sub"] == 1]
    assert len(mids) == 5 and all(not row["kept"] and row["reason"] == "quiet" for row in mids)
    ungated = analyze_beats(path, beats=_beats(BEATS), subdivide=2)
    assert len(_interior(ungated)) == 11


def test_subdivided_points_pass_min_energy(tmp_path):
    # librosa tracks the clicks; the silent midpoints have no onset strength.
    path = _clicks(tmp_path / "e.wav", BEATS)
    r = analyze_beats(path, subdivide=2, min_energy=0.2, debug=True)
    assert len(_interior(r)) == len(r["beats"]) >= 5
    mids = [row for row in r["debug"] if row["sub"] == 1]
    assert mids and all(row["reason"] == "low energy" for row in mids)


def test_subdivide_respects_min_interval(song):
    r = analyze_beats(song, beats=_beats(BEATS), subdivide=4, min_interval=0.4)
    assert np.all(np.diff(r["cut_points"][:-1]) >= 0.4 - 1e-9)
    assert _interior(r) == pytest.approx(np.arange(1.0, 6.01, 0.5))
    zero = analyze_beats(song, beats=_beats(BEATS), subdivide=4, min_interval=0.0)
    assert len(_interior(zero)) == 21  # min-interval 0 is applied as given


def test_subdivide_with_beat_step_counts_subdivided_points(song):
    r = analyze_beats(song, beats=_beats(BEATS), subdivide=2, beat_step=2)
    assert _interior(r) == pytest.approx(BEATS)
    r3 = analyze_beats(song, beats=_beats(BEATS), subdivide=2, beat_step=3)
    assert _interior(r3) == pytest.approx([1.0, 2.5, 4.0, 5.5])


def test_subdivide_applies_beat_offset(song):
    r = analyze_beats(song, beats=_beats(BEATS), subdivide=2, beat_offset=-0.05)
    assert _interior(r) == pytest.approx(np.arange(1.0, 6.01, 0.5) - 0.05)


@pytest.mark.parametrize("times", [[], [2.0]])
def test_subdivide_with_fewer_than_two_beats(song, times):
    r = analyze_beats(song, beats=_beats(times), subdivide=4, debug=True)
    assert _interior(r) == pytest.approx(times)
    assert [row["sub"] for row in r["debug"]] == [0] * len(times)


def test_subdivide_downbeats_splits_bars(song):
    beats = _beats(BEATS)
    beats["downbeats"] = [1.0, 3.0, 5.0]
    r = analyze_beats(song, beats=beats, cut_on="downbeats", subdivide=2)
    assert _interior(r) == pytest.approx([1.0, 2.0, 3.0, 4.0, 5.0])


@pytest.mark.parametrize("mode", ["spikes", "drops"])
def test_subdivide_ignored_outside_beats_mode(song, mode):
    a = analyze_beats(song, mode=mode, debug=True)
    b = analyze_beats(song, mode=mode, debug=True, subdivide=4)
    assert a == b


@pytest.mark.parametrize("bad", [0, -2, 1.5, True])
def test_subdivide_rejects_invalid_values(song, bad):
    with pytest.raises(ValueError, match="subdivide"):
        analyze_beats(song, subdivide=bad)


# ---- CLI, presets, debug table, --auto ----------------------------------------------------------

def _fake_analyze(monkeypatch):
    seen = {}

    def fake(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 1.0, 2.0], "clip_count": 2, "debug": []}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    return seen


def test_cli_default_and_forwarding(monkeypatch):
    assert parse_args(BASE).subdivide == 1
    seen = _fake_analyze(monkeypatch)
    assert cli.main(["--audio", "a.wav", "--dry-run"]) == 0
    assert seen["subdivide"] == 1
    assert cli.main(["--audio", "a.wav", "--dry-run", "--subdivide", "4"]) == 0
    assert seen["subdivide"] == 4


@pytest.mark.parametrize("bad", ["0", "-1", "1.5", "x"])
def test_cli_rejects_invalid_subdivide(bad):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--subdivide", bad])


def test_cli_notes_subdivide_is_ignored_outside_beats_mode(monkeypatch, capsys):
    _fake_analyze(monkeypatch)
    assert cli.main(["--audio", "a.wav", "--dry-run", "--mode", "spikes", "--subdivide", "2"]) == 0
    assert "only applies in beats mode; ignored in spikes mode" in capsys.readouterr().out
    assert cli.main(["--audio", "a.wav", "--dry-run", "--subdivide", "2"]) == 0
    assert "ignored" not in capsys.readouterr().out


def test_subdivide_in_presets_and_explicit_flag_wins(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("subdivide: 2\n")
    assert parse_args(BASE + ["--preset", str(p)]).subdivide == 2
    assert parse_args(BASE + ["--preset", str(p), "--subdivide", "1"]).subdivide == 1
    p.write_text("subdivide: 2.5\n")
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--preset", str(p)])


def test_debug_table_sub_column_only_when_subdividing():
    row = {"time": 1.0, "gap": 1.0, "level_db": -1.0, "onset": 0.5, "bass": 0.2, "kept": True, "reason": ""}
    plain = cli.format_debug_table([row]).splitlines()
    assert "Sub" not in plain[0]
    lines = cli.format_debug_table([{**row, "sub": 0}, {**row, "time": 1.5, "sub": 1}]).splitlines()
    assert "Sub" in lines[0] and lines[0].endswith("Kept")
    assert lines[2].split("|")[6].strip() == "" and lines[3].split("|")[6].strip() == "+1"


def test_auto_respects_user_subdivide(tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "available", lambda module: False)
    path = _clicks(tmp_path / "a.wav", np.arange(0.0, 9.9, 0.5), seconds=10.0)
    plain = auto.choose(path, "fast").values()
    sub = auto.choose(path, "fast", user_set={"subdivide"}, user_values={"subdivide": 2}).values()
    assert sub["mode"] == "beats"  # fast style would cut on spikes; subdivide needs the beat grid
    med = auto.choose(path, "medium").values()
    med2 = auto.choose(path, "medium", user_set={"subdivide"}, user_values={"subdivide": 2}).values()
    assert med2["min_interval"] == pytest.approx(med["min_interval"] / 2, abs=0.002)
    assert "subdivide" not in plain
    # A mode the user set is never overridden.
    kept = auto.choose(path, "fast", user_set={"subdivide", "mode"},
                       user_values={"subdivide": 2, "mode": "spikes"}).values()
    assert "mode" not in kept
