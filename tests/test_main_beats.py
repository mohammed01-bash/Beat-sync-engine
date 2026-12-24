"""--main-beats: only the --auto cuts on a tracked beat, and whole rolls, stay."""

import numpy as np
import pytest

import main as cli
from main import format_debug_table, main_beats_line, parse_args
from src import main_beats as mb
from src.audio_analyzer import _Candidate, _keep_main_beats

BEATS = np.arange(1.0, 9.0, 0.5)


def _run(hits, beats=BEATS, gate=-5.0):
    """``hits``: ``(time, label, level[, reason])``. Returns ``(fit, kept times, candidates)``."""
    cands = [_Candidate(time=h[0], cut_time=h[0], hit=h[1], level_db=h[2], hit_index=None if h[3:] else i,
                        reason=h[3] if h[3:] else None) for i, h in enumerate(hits)]
    names = {"K": "kick", "S": "snare", "H": "hat"}
    drums = {"times": [h[0] for h in hits], "types": [{names[p[0]] for p in h[1].split("+") if p} for h in hits]}
    fit = _keep_main_beats(cands, beats, drums, 10.0, gate, 0.04)
    return fit, [c.time for c in cands if c.reason is None], cands


def test_hits_between_beats_go():
    on = [(t, "K", -3.0) for t in BEATS]
    fit, kept, cands = _run(sorted(on + [(2.25, "S", 0.0), (3.38, "K+S", 0.0)]))
    assert kept == list(BEATS)
    assert (fit["before"], fit["cuts"], fit["misfit"]) == (18, 16, None)
    assert [c.reason for c in cands if c.reason] == ["off beat"] * 2


def test_late_grid_is_corrected_and_cuts_stay_on_the_hit():
    hits = [(t - 0.05, "K", -3.0) for t in BEATS[:-1]] + [(BEATS[-1] - 0.11, "S", -3.0)]
    fit, kept, _ = _run(hits)
    assert fit["offset"] == pytest.approx(-0.05)
    assert kept == [h[0] for h in hits]  # the last one is 110 ms from the beat, 60 ms once corrected


def test_loudest_hit_of_a_beat_wins():
    hits = [(t, "K", -3.0) for t in BEATS[:-1]] + [(8.46, "S", -8.0), (8.51, "K+S", -6.0)]
    assert _run(hits)[1] == [*BEATS[:-1], 8.51]


def test_empty_beats_stay_empty():
    hits = [(t, "K", -3.0) for t in BEATS[::3]]
    assert _run(hits)[1] == list(BEATS[::3])


@pytest.mark.parametrize("n, stays", [(2, 1), (3, 1), (4, 4), (7, 7)])
def test_only_whole_rolls_keep_their_off_beat_hits(n, stays):
    roll = [(6.5 + 0.13 * i, "S", -3.0) for i in range(n)]
    fit, kept, cands = _run([(t, "K", -3.0) for t in BEATS[:10]] + roll)
    assert sum(t >= 6.5 for t in kept) == stays
    assert fit["rolls"] == (n if n >= 4 else 0) == sum(c.tag == "roll" for c in cands)


def test_roll_gap_limit():
    assert mb.in_rolls([0.0, 0.2, 0.4, 0.6]).all()
    assert not mb.in_rolls([0.0, 0.2, 0.4, 0.61]).any()
    assert list(mb.in_rolls([0.0, 1.0, 1.1, 1.2, 1.3, 2.0])) == [False, True, True, True, True, False]
    assert mb.in_rolls([]).size == 0


def test_steady_hits_follow_the_same_rule():
    """They carry no kick/snare label, so they don't measure the grid, but they need a beat too."""
    hits = [(t, "K", -3.0) for t in BEATS[:8]] + [(5.5, "H", -5.0), (6.25, "H", -5.0)]
    fit, kept, _ = _run(hits)
    assert fit["hits"] == 8 and 5.5 in kept and 6.25 not in kept


@pytest.mark.parametrize("hits, beats, why", [
    (BEATS, [], "no beats"), (BEATS, [1.0], "no beats"),
    (BEATS[:3], BEATS, "only 3"), ([], BEATS, "only 0"),
    (BEATS, np.cumsum([1.0] + [0.5, 0.13, 0.4, 0.12] * 4), "irregular"),
    (BEATS + np.tile([-0.05, 0.05, 0.0, 0.08], 4), BEATS, "scattered"),
])
def test_grid_that_does_not_fit_keeps_every_cut(hits, beats, why):
    fit, kept, cands = _run([(t, "K", -3.0) for t in hits] + [(9.73, "S", -3.0)], beats)
    assert why in fit["misfit"] and len(kept) == len(cands) == fit["cuts"]
    assert why in main_beats_line(fit) and f"All {len(cands)} --auto cuts stay" in main_beats_line(fit)


def test_missed_beats_are_not_irregular():
    beats = np.delete(BEATS, [3, 4, 9])
    assert _run([(t, "K", -3.0) for t in beats], beats)[0]["misfit"] is None


def test_line_reports_the_offset():
    fit = {"misfit": None, "cuts": 5, "before": 9, "rolls": 0, "quiet_snares": 0, "offset": -0.02}
    assert "5 of 9" in main_beats_line(fit) and "20 ms late" in main_beats_line(fit)
    assert "4 roll hits" in main_beats_line({**fit, "rolls": 4})
    line = main_beats_line({**fit, "quiet_snares": 3, "snare_limit": -9.5})
    assert "3 quiet snares" in line and "-9.5 dB" in line


KICKS = [(t, "K", -1.0) for t in BEATS[::2]]


def test_quiet_snares_on_a_free_beat_come_back():
    snares = [(t, "S", -9.0, "quiet") for t in BEATS[1::2]]
    fit, kept, cands = _run(sorted(KICKS + snares))
    assert kept == list(BEATS)
    assert fit["quiet_snares"] == 8 and fit["snare_limit"] == -12.0 and fit["cuts"] == 8
    back = [c for c in cands if c.tag == "quiet snare"]
    assert len(back) == 8 and all(c.hit_kind == "snare" and cands[c.hit_index] is c for c in back)


@pytest.mark.parametrize("extra", [
    (1.25, "S", -9.0, "quiet"),  # off beat
    (1.5, "K", -9.0, "quiet"), (1.5, "K+S", -9.0, "quiet"), (1.5, "H", -9.0, "quiet"),  # not only a snare
    (1.5, "S", -12.5, "quiet"),  # below the floor
    (1.03, "S", -9.0, "quiet"),  # the beat has its cut
    (1.5, "S", -9.0, "low energy"),  # dropped for another reason than its level
])
def test_other_quiet_hits_stay_out(extra):
    assert _run(sorted(KICKS + [extra]))[1] == list(BEATS[::2])


def test_loud_snares_set_the_limit():
    """In a song with loud snares a much quieter one is no beat: P90 - 4 dB, or the gate."""
    loud = [(t, "S", 0.0) for t in BEATS[1:-2:2]]
    fit, kept, _ = _run(sorted(KICKS + loud + [(BEATS[-1], "S", -5.5, "quiet")]))
    assert fit["snare_limit"] == -5.0 and BEATS[-1] not in kept


def test_only_one_quiet_snare_per_beat_and_the_loudest():
    pair = [(1.48, "S", -10.0, "quiet"), (1.53, "S*", -9.0, "quiet")]
    assert _run(sorted(KICKS + pair))[1][:3] == [1.0, 1.53, 2.0]


def test_no_quiet_snares_without_a_grid():
    hits = sorted(KICKS + [(1.5, "S", -9.0, "quiet")])
    fit, kept, _ = _run(hits, [])
    assert fit["quiet_snares"] == 0 and len(kept) == len(KICKS)


def test_flag_is_off_by_default():
    base = ["--audio", "a", "--dry-run", "--auto"]
    assert parse_args(base).main_beats is False
    assert parse_args(base + ["--main-beats"]).main_beats is True


@pytest.fixture
def fake_song(tmp_path, monkeypatch):
    """Kicks on the beat plus one off it, with faked stems and beats."""
    import soundfile as sf

    from src.ai import beat_tracking, stems

    sr = 22050
    y = np.random.default_rng(0).normal(0, 1e-5, 7 * sr)
    t = np.arange(int(0.1 * sr)) / sr
    noise = np.diff(np.random.default_rng(1).uniform(-1, 1, t.size + 2), 2)
    for h in (1.0, 1.5, 2.0, 2.5, 3.0, 3.25, 3.5, 4.0):
        y[int(h * sr):int(h * sr) + t.size] += np.sin(2 * np.pi * 60 * t) * np.exp(-t * 40)
    for h in (0.5, 4.6, 5.1, 5.7, 6.2):  # hats, so the kicks' click is not the brightest sound
        y[int(h * sr):int(h * sr) + t.size] += 0.5 * noise / np.abs(noise).max() * np.exp(-t * 60)
    path = tmp_path / "a.wav"
    sf.write(path, y, sr, subtype="FLOAT")
    monkeypatch.setattr(stems, "separate", lambda *a, **k: {n: path for n in ("drums", "bass", "other", "vocals")})
    beats = {"bpm": 120.0, "beats": list(np.arange(0.5, 6.6, 0.5)), "downbeats": [], "tracker": "beatthis"}
    monkeypatch.setattr(beat_tracking, "track", lambda *a, **k: beats)
    return str(path)


def _cuts(fake_song, capsys, *extra):
    assert cli.main(["--audio", fake_song, "--dry-run", "--beat-tracker", "beatthis", *extra]) == 0
    out = capsys.readouterr().out
    return [float(x) for x in out.split("Cuts (")[1].split(": ", 1)[1].split(", ")], out


def test_cli_drops_the_off_beat_hit(fake_song, capsys):
    before, _ = _cuts(fake_song, capsys, "--auto")
    after, out = _cuts(fake_song, capsys, "--auto", "--main-beats")
    assert len(before) == 8 and set(after) < set(before)
    assert np.allclose(set(before).difference(after).pop(), 3.25 - 2 / 30, atol=0.03)
    assert "no (off beat)" in out and "Main beats: 7 of 8 cuts" in out


def test_cli_notes_when_it_cannot_apply(fake_song, capsys):
    before, _ = _cuts(fake_song, capsys, "--mode", "spikes", "--hits", "kick")
    after, out = _cuts(fake_song, capsys, "--mode", "spikes", "--hits", "kick", "--main-beats")
    assert before == after and "--main-beats needs --auto" in out
