"""--cut-808: struck 808s of the bass stem get cuts of their own, off the grid; slides and swells don't."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats
from tests.test_drum_hits import _hat, _kick

SR = 44100


def _note(freqs, seconds, click=0.5):
    """An 808 note gliding through ``freqs``; ``click`` is the strike at its start."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f = np.interp(t, np.linspace(0, seconds, len(freqs)), freqs)
    env = np.minimum(1.0, t / 0.004) * np.minimum(1.0, (seconds - t) / 0.02)
    return 0.6 * env * np.sin(2 * np.pi * np.cumsum(f) / SR) + click * np.sin(2 * np.pi * 300 * t) * np.exp(-t * 50) * np.minimum(1.0, t / 0.001)


def _bass(notes, seconds=6.0, gain=1.0):
    y = np.zeros(int(seconds * SR))
    for t, note in notes:
        i = int(t * SR)
        y[i:i + note.size] += note
    return (gain * y).astype(np.float32)


def _struck(attacks):
    return [a["time"] for a in attacks if a["decision"] == "808"]


def test_struck_notes_are_808s_slides_and_swells_are_not():
    slide = _note([50, 50, 50, 75, 75, 75], 1.5)  # the pitch moves up in the middle of the note
    swell = _note([50, 50], 1.2, click=0.0) * np.linspace(0.0, 1.0, int(1.2 * SR)) ** 2  # comes up, never struck
    a = dh.attacks_808(_bass([(0.5, _note([50, 50], 0.6)), (1.5, slide), (3.5, swell), (5.0, _note([60, 60], 0.6))]), SR)
    assert _struck(a) == pytest.approx([0.5, 1.5, 5.0], abs=0.02)


def test_a_new_strike_while_the_last_note_rings_counts():
    a = dh.attacks_808(_bass([(0.5, _note([50, 50], 0.4)), (0.9, _note([50, 50], 0.4)), (1.3, _note([58, 58], 0.4))]), SR)
    assert _struck(a) == pytest.approx([0.5, 0.9, 1.3], abs=0.02)


def test_silence_and_clicks_without_low_end():
    assert dh.attacks_808(np.zeros(0, np.float32), SR) == [] and dh.attacks_808(np.zeros(SR, np.float32), SR) == []
    click = _note([50, 50], 0.3) - _note([50, 50], 0.3, click=0.0)
    a = dh.attacks_808(_bass([(0.5, _note([50, 50], 0.8)), (2.5, click)]), SR)
    assert _struck(a) == pytest.approx([0.5], abs=0.02)
    assert any(x["decision"] == "no low end" and abs(x["time"] - 2.5) < 0.02 for x in a)


def _drums(kicks):
    rng, y = np.random.default_rng(1), np.zeros(int(6 * SR))
    for t in kicks:
        k = _kick(rng)
        y[int(t * SR):int(t * SR) + k.size] += 0.9 * k
    for t in np.arange(0.25, 5.6, 0.5):
        h = _hat(rng)
        y[int(t * SR):int(t * SR) + h.size] += 0.05 * h
    return y.astype(np.float32)


def _cuts(tmp_path, kicks, bass, **kw):
    path = str(tmp_path / "drums.wav")
    y = _drums(kicks)
    sf.write(path, y, SR, subtype="FLOAT")
    hits = dh.classify(y, SR)
    n = len(hits["times"])
    r = analyze_beats(path, mode="spikes", min_level_db=-5.0, min_interval=0.0, drum_hits=hits,
                      hit_types=["kick", "snare"], debug=True, attacks_808=bass and dh.attacks_808(bass[0], SR), **kw)
    assert len(hits["times"]) == n  # the caller's hits are not modified
    return r


def test_808s_cut_between_the_drum_hits(tmp_path):
    bass = _bass([(1.02, _note([50, 50], 0.5)), (2.13, _note([50, 50], 0.5)), (3.37, _note([50, 65], 0.5))])
    plain = _cuts(tmp_path, [1.0, 3.0], None)
    r = _cuts(tmp_path, [1.0, 3.0], [bass])
    assert plain["cut_points"][1:-1] == pytest.approx([1.0, 3.0], abs=0.02) and "attacks_808" not in plain
    # 1.02 is the low end of the kick at 1.0: one cut, not two
    assert r["cut_points"][1:-1] == pytest.approx([1.0, 2.13, 3.0, 3.37], abs=0.02)
    assert [d["hit"] for d in r["debug"] if d["kept"]] == ["K+S", "K808", "K+S", "K808"]
    assert [a["decision"] for a in r["attacks_808"] if a["decision"].startswith("808")] == ["808 under a drum hit", "808", "808"]
    assert r["hits"]["k808"]["cuts"] == 2


def test_quiet_808s_do_not_pass_the_level_limit(tmp_path):
    bass = _bass([(2.13, _note([50, 50], 0.5))], gain=0.4)
    r = _cuts(tmp_path, [1.0, 3.0], [bass])
    assert r["cut_points"][1:-1] == pytest.approx([1.0, 3.0], abs=0.02)
    assert "808, too quiet" in [a["decision"] for a in r["attacks_808"]]


def test_a_loud_hat_does_not_take_a_quiet_808s_kick(tmp_path):
    path, rng = str(tmp_path / "d.wav"), np.random.default_rng(1)
    y, hat = _drums([1.0, 3.0]), _hat(rng)
    y[int(2.13 * SR):int(2.13 * SR) + hat.size] += (0.9 * hat / np.abs(hat).max()).astype(np.float32)
    sf.write(path, y, SR, subtype="FLOAT")
    bass = _bass([(2.13, _note([50, 50], 0.5))], gain=0.4)
    r = analyze_beats(path, mode="spikes", min_level_db=-5.0, min_interval=0.0, drum_hits=dh.classify(y, SR),
                      hit_types=["kick", "snare"], debug=True, attacks_808=dh.attacks_808(bass, SR))
    hat_row = min(r["debug"], key=lambda d: abs(d["time"] - 2.13))
    assert hat_row["hit"] == "H" and hat_row["level_db"] > -5.0 and not hat_row["kept"]


def test_cli_flag_is_opt_in_and_only_for_spikes(tmp_path, monkeypatch, capsys):
    from src.ai import stems

    drums, bass = str(tmp_path / "d.wav"), str(tmp_path / "b.wav")
    sf.write(drums, _drums([1.0, 3.0]), SR, subtype="FLOAT")
    sf.write(bass, _bass([(2.13, _note([50, 50], 0.5))]), SR, subtype="FLOAT")
    monkeypatch.setattr(stems, "separate", lambda a, d: {"drums": drums, "bass": bass, "other": drums, "vocals": drums})
    base = ["--audio", drums, "--dry-run", "--hits", "kick"]
    assert cli.parse_args(["--audio", "a", "--dry-run", "--auto"]).cut_808 is False
    assert cli.main([*base, "--mode", "spikes"]) == 0
    assert "K808" not in capsys.readouterr().out
    assert cli.main([*base, "--mode", "spikes", "--cut-808"]) == 0
    out = capsys.readouterr().out
    assert "K808" in out and "808 candidates (bass stem)" in out
    assert cli.main([*base, "--cut-808"]) == 0
    out = capsys.readouterr().out
    assert "K808" not in out and "--cut-808 only applies in spikes mode" in out
