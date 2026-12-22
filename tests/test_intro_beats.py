"""--intro-beats: cuts on real onsets of the intro before the first 808, never on an empty step."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats
from tests.test_cut_808 import SR, _bass, _drums, _note

STRIKES = [6.0, 6.4, 6.8, 7.2, 7.6, 8.0]
INTRO = [4.0, 4.4, 4.8, 5.2, 5.6]


def _mix(intro, gain=0.25, extra=()):
    y = _bass([*((t, gain * _note([55, 55], 0.25)) for t in intro), *extra,
               *((t, _note([50, 50], 0.35)) for t in STRIKES)], seconds=9.0)
    return y


def _beats(y, strikes=STRIKES, gate=-5.0):
    return [r["time"] for r in dh.intro_beats(dh.low_onsets(y, SR, 6.0), strikes, gate) if r["decision"] == "beat"]


def test_a_quiet_intro_is_judged_by_its_own_loudness():
    assert _beats(_mix(INTRO)) == pytest.approx(INTRO, abs=0.025)  # 12 dB under the 808s, 0.4 s before them


def test_onsets_too_quiet_for_their_section_do_not_count():
    y = _mix([5.2, 5.6], gain=0.8, extra=[(4.8, 0.2 * _note([55, 55], 0.25))])
    rows = dh.intro_beats(dh.low_onsets(y, SR, 6.0), STRIKES, -5.0)
    assert [r["time"] for r in rows if r["decision"] == "beat"] == pytest.approx([5.2, 5.6], abs=0.025)
    assert any(abs(r["time"] - 4.8) < 0.03 and r["decision"] == "too quiet for its section" for r in rows)


def test_an_empty_step_ends_the_walk_and_gets_no_cut():
    assert _beats(_mix([4.0, 4.4, 5.2, 5.6], gain=0.8)) == pytest.approx([5.2, 5.6], abs=0.025)
    assert _beats(_mix([], gain=0.8)) == []


def test_onsets_between_the_steps_do_not_count():
    y = _mix([5.2, 5.6], gain=0.8, extra=[(5.03, 0.8 * _note([55, 55], 0.08))])
    rows = dh.intro_beats(dh.low_onsets(y, SR, 6.0), STRIKES, -5.0)
    assert [r["time"] for r in rows if r["decision"] == "beat"] == pytest.approx([5.2, 5.6], abs=0.025)
    assert any(abs(r["time"] - 5.03) < 0.03 and r["decision"] == "not on an 808 step" for r in rows)


def test_common_steps():
    assert dh.common_steps(np.cumsum([0, .4, .4, .4, .5, .4, .5, .5, .4, 3.0])) == pytest.approx([.4, .5])
    assert dh.common_steps([1.0, 2.0]) == [] and dh.common_steps([]) == []
    assert dh.intro_beats([{"time": 1.0, "low_rise_db": 30.0, "level_db": 0.0}], [], -5.0) == []


def test_silence():
    assert dh.low_onsets(np.zeros(0, np.float32), SR, 1.0) == [] and dh.low_onsets(np.zeros(SR, np.float32), SR, 1.0) == []


def _analyze(tmp_path, kicks, onsets):
    path, y = str(tmp_path / "d.wav"), np.pad(_drums(kicks), (0, 3 * SR))
    sf.write(path, y, SR, subtype="FLOAT")
    return analyze_beats(path, mode="spikes", min_level_db=-5.0, min_interval=0.0, drum_hits=dh.classify(y, SR),
                         hit_types=["kick"], debug=True, intro_onsets=onsets,
                         attacks_808=dh.attacks_808(_bass([(t, _note([50, 50], 0.35)) for t in STRIKES], 9.0), SR))


def test_drums_in_the_intro_switch_it_off(tmp_path):
    onsets = dh.low_onsets(_mix(INTRO, gain=0.8), SR, 6.0)
    r = _analyze(tmp_path, [1.0], onsets)
    assert r["intro_beats"] == [] and r["cut_points"][1:-1] == pytest.approx([1.0, *STRIKES], abs=0.025)
    assert "intro_beats" not in _analyze(tmp_path, [1.0], None)


def test_cli_flag_is_opt_in_and_needs_cut_808(tmp_path, monkeypatch, capsys):
    from src.ai import stems

    y = {"drums": np.pad(_drums([]), (0, 3 * SR)), "mix": _mix(INTRO, gain=0.8),
         "bass": _bass([(t, _note([50, 50], 0.35)) for t in STRIKES], 9.0)}
    y["drums"][int(8.5 * SR)] = 1.0  # one loud click: the hats stay under the level limit
    p = {k: str(tmp_path / f"{k}.wav") for k in y}
    for k, v in y.items():
        sf.write(p[k], v, SR, subtype="FLOAT")
    monkeypatch.setattr(stems, "separate", lambda a, d: {"drums": p["drums"], "bass": p["bass"],
                                                         "other": p["drums"], "vocals": p["drums"]})
    assert cli.parse_args(["--audio", "a", "--dry-run", "--auto", "--cut-808"]).intro_beats is False
    base = ["--audio", p["mix"], "--dry-run", "--hits", "kick", "--mode", "spikes", "--analyze-on", "drums"]

    def cuts(*flags):
        assert cli.main([*base, *flags]) == 0
        out = capsys.readouterr().out
        line = next(l for l in out.splitlines() if l.startswith("Cuts ("))
        return [float(x) for x in line.split(": ")[1].split(", ") if x and float(x) < 8.2], out

    assert cuts("--cut-808")[0] == pytest.approx(STRIKES, abs=0.025)
    got, out = cuts("--cut-808", "--intro-beats")
    assert got == pytest.approx([*INTRO, *STRIKES], abs=0.025) and "Intro beats" in out
    assert "--intro-beats needs --cut-808" in cuts("--intro-beats")[1]
