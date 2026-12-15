"""--snap-to-onset: move kept cuts to the strongest nearby drum hit."""

import math

import numpy as np
import pytest
import soundfile as sf

import main as cli
from main import parse_args
from src.audio_analyzer import _Candidate, _onset_peaks, _snap_cuts, analyze_beats

SR = 22050
BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def _clicks(path, times, seconds=6.0, gains=None):
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    click = np.sin(2 * np.pi * 1000 * np.arange(int(0.02 * SR)) / SR) * np.hanning(int(0.02 * SR))
    for k, t in enumerate(times):
        i = int(t * SR)
        y[i:i + click.size] += (gains[k] if gains else 1.0) * click.astype(np.float32)
    sf.write(str(path), y, SR)
    return str(path)


def _beats(times):
    return {"bpm": 60.0, "beats": list(times), "downbeats": [], "tracker": "beatthis"}


def _kept(times, offset=0.0):
    return [_Candidate(time=t, cut_time=t + offset) for t in times]


def _hit(path):
    """Onset times the snapper sees in ``path`` (the click positions plus detector latency)."""
    y = sf.read(path)[0].astype(np.float32)
    return _onset_peaks(y, SR)[0]


# ---- _snap_cuts (hand-made onsets) ----------------------------------------------------------------

def test_snap_moves_to_strongest_onset_in_window():
    cands = _kept([1.0, 2.0])
    on, st = np.array([0.97, 1.03, 2.5]), np.array([0.3, 0.9, 1.0])
    cuts = _snap_cuts(cands, 4.0, 0.0, on, st, 0.05)
    assert cuts == [0.0, 1.03, 2.0, 4.0]  # 2.5 is outside 2.0's window
    assert cands[0].snap_ms == pytest.approx(30.0) and cands[1].snap_ms == 0.0


def test_snap_no_onset_keeps_every_cut():
    cands = _kept([1.0, 2.0, 3.0])
    assert _snap_cuts(cands, 4.0, 0.0, np.zeros(0), np.zeros(0), 0.07) == [0.0, 1.0, 2.0, 3.0, 4.0]
    assert all(c.snap_ms == 0.0 for c in cands)


def test_two_cuts_competing_for_one_onset_second_stays_on_grid():
    cands = _kept([1.0, 1.04])
    cuts = _snap_cuts(cands, 3.0, 0.0, np.array([1.02]), np.array([1.0]), 0.05)
    assert cuts == [0.0, 1.02, 1.04, 3.0]
    assert cands[1].snap_ms == 0.0


def test_snap_never_reorders_past_the_next_cut():
    # The first cut's best onset lies after the next cut: it stays put.
    cands = _kept([1.0, 1.05])
    cuts = _snap_cuts(cands, 3.0, 0.0, np.array([1.06]), np.array([1.0]), 0.07)
    assert cuts == [0.0, 1.0, 1.06, 3.0]


def test_offset_is_added_after_snapping_and_window_is_around_the_grid_time():
    # Grid 1.0, offset -0.1 (cut at 0.9). The hit at 1.03 is 30 ms from the grid time
    # (in the window) but 130 ms from the offset cut.
    cands = _kept([1.0], offset=-0.1)
    cuts = _snap_cuts(cands, 3.0, -0.1, np.array([1.03]), np.array([1.0]), 0.05)
    assert cuts[1] == pytest.approx(0.93)
    assert cands[0].snap_ms == pytest.approx(30.0)


def test_snap_keeps_cut_inside_the_song():
    cands = _kept([0.05], offset=-0.05)  # cut at 0.0 + ... snapping to 0.02 would give -0.03
    cands[0].cut_time = 0.01
    cuts = _snap_cuts(cands, 3.0, -0.05, np.array([0.02]), np.array([1.0]), 0.05)
    assert cuts == [0.0, 0.01, 3.0]


def test_snap_ignores_dropped_candidates():
    cands = _kept([1.0, 2.0])
    cands[1].reason = "quiet"
    assert _snap_cuts(cands, 3.0, 0.0, np.array([1.02, 2.01]), np.array([1.0, 1.0]), 0.05) == [0.0, 1.02, 3.0]


# ---- analyze_beats ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def offgrid(tmp_path_factory):
    # Hits 30 ms after grid times 1, 2, 3; nothing near 4.
    return _clicks(tmp_path_factory.mktemp("snap") / "s.wav", [1.03, 2.03, 3.03])


GRID = [1.0, 2.0, 3.0, 4.0]


def test_zero_ms_gives_identical_output(offgrid):
    plain = analyze_beats(offgrid, beats=_beats(GRID), debug=True, beat_offset=-0.05)
    zero = analyze_beats(offgrid, beats=_beats(GRID), debug=True, beat_offset=-0.05, snap_to_onset=0)
    assert plain == zero
    assert "snap_to_onset" not in plain and all("snap_ms" not in r for r in plain["debug"])


def test_snap_moves_cuts_onto_hits_and_leaves_the_rest(offgrid):
    hits = _hit(offgrid)
    r = analyze_beats(offgrid, beats=_beats(GRID), snap_to_onset=70, debug=True)
    cuts = r["cut_points"][1:-1]
    assert len(cuts) == 4 and cuts == sorted(cuts)
    for c, t in zip(cuts[:3], (1.03, 2.03, 3.03)):
        assert np.min(np.abs(hits - c)) < 1e-6 and abs(c - t) < 0.02
    assert cuts[3] == 4.0  # no hit within 70 ms
    snaps = [row["snap_ms"] for row in r["debug"]]
    assert all(15 < s < 50 for s in snaps[:3]) and snaps[3] == 0.0
    assert r["snap_to_onset"] == 70


def test_snap_window_too_small_keeps_grid(offgrid):
    r = analyze_beats(offgrid, beats=_beats(GRID), snap_to_onset=5)
    assert r["cut_points"][1:-1] == GRID


def test_offset_applied_after_snap(offgrid):
    a = analyze_beats(offgrid, beats=_beats(GRID), snap_to_onset=70)["cut_points"][1:-1]
    b = analyze_beats(offgrid, beats=_beats(GRID), snap_to_onset=70, beat_offset=-0.1)["cut_points"][1:-1]
    assert np.allclose(np.array(b), np.array(a) - 0.1, atol=1e-6)


def test_competing_cuts_in_analysis(tmp_path):
    path = _clicks(tmp_path / "c.wav", [2.02])
    hit = float(_hit(path)[0])
    r = analyze_beats(path, beats=_beats([2.0, 2.04]), snap_to_onset=60, debug=True)
    assert r["cut_points"][1:-1] == pytest.approx([hit, 2.04], abs=1e-6)
    assert [row["snap_ms"] for row in r["debug"]][1] == 0.0


def test_snap_never_adds_removes_or_reorders(tmp_path):
    rng = np.random.default_rng(3)
    hits = np.sort(rng.uniform(0.3, 9.5, 40))
    path = _clicks(tmp_path / "r.wav", hits, seconds=10.0, gains=list(rng.uniform(0.2, 1.0, 40)))
    grid = np.arange(0.25, 9.8, 0.125).tolist()
    plain = analyze_beats(path, beats=_beats(grid), beat_offset=-0.03)["cut_points"]
    snapped = analyze_beats(path, beats=_beats(grid), beat_offset=-0.03, snap_to_onset=100)["cut_points"]
    assert len(snapped) == len(plain)
    assert all(b > a for a, b in zip(snapped, snapped[1:]))


def test_snap_uses_snap_audio_when_given(tmp_path, offgrid):
    drums = _clicks(tmp_path / "d.wav", [0.97, 1.97, 2.97])
    r = analyze_beats(offgrid, beats=_beats(GRID), snap_to_onset=70, snap_audio=drums)
    assert all(abs(c - t) < 0.02 for c, t in zip(r["cut_points"][1:4], (0.97, 1.97, 2.97)))


def test_snap_on_silence_keeps_everything(tmp_path):
    path = str(tmp_path / "z.wav")
    sf.write(path, np.zeros(SR * 3, dtype=np.float32), SR)
    r = analyze_beats(path, beats=_beats([1.0, 2.0]), snap_to_onset=70)
    assert r["cut_points"][1:-1] == [1.0, 2.0]


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf])
def test_invalid_snap_values(offgrid, bad):
    with pytest.raises(ValueError, match="snap_to_onset"):
        analyze_beats(offgrid, snap_to_onset=bad)


# ---- CLI ----------------------------------------------------------------------------------------

def _fake_analyze(monkeypatch):
    seen = {}

    def fake(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 1.0, 2.0], "clip_count": 2, "debug": []}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    return seen


def test_cli_default_off_and_forwarded(monkeypatch):
    assert parse_args(BASE).snap_to_onset == 0.0
    seen = _fake_analyze(monkeypatch)
    assert cli.main(["--audio", "a.wav", "--dry-run"]) == 0
    assert seen["snap_to_onset"] == 0.0 and "snap_audio" not in seen
    assert cli.main(["--audio", "a.wav", "--dry-run", "--snap-to-onset", "70"]) == 0
    assert seen["snap_to_onset"] == 70.0 and "snap_audio" not in seen


@pytest.mark.parametrize("bad", ["-1", "nan", "inf", "x"])
def test_cli_rejects_invalid(bad):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--snap-to-onset", bad])


def test_cli_snaps_on_drums_stem_with_stems(tmp_path, monkeypatch):
    from tests.ai_fakes import install_fake_demucs, tone

    install_fake_demucs(monkeypatch)
    seen = _fake_analyze(monkeypatch)
    song = tone(tmp_path / "song.wav")
    assert cli.main(["--audio", song, "--dry-run", "--stems", "--stems-dir", str(tmp_path / "st"),
                     "--snap-to-onset", "50"]) == 0
    assert seen["snap_audio"].endswith("drums.wav")


def test_snap_in_presets_and_explicit_flag_wins(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("snap-to-onset: 70\n")
    assert parse_args(BASE + ["--preset", str(p)]).snap_to_onset == 70.0
    assert parse_args(BASE + ["--preset", str(p), "--snap-to-onset", "0"]).snap_to_onset == 0.0


def test_debug_table_snap_column_only_when_snapping():
    row = {"time": 1.0, "gap": 1.0, "level_db": -1.0, "onset": 0.5, "bass": 0.2, "kept": True, "reason": ""}
    assert "Snap" not in cli.format_debug_table([row]).splitlines()[0]
    lines = cli.format_debug_table([{**row, "snap_ms": 12.3},
                                    {**row, "kept": False, "reason": "quiet", "snap_ms": None}]).splitlines()
    assert "Snap" in lines[0] and lines[0].endswith("Kept")
    assert lines[2].split("|")[6].strip() == "+12.3" and lines[3].split("|")[6].strip() == ""
