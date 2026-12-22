"""--cut-808: a drums-stem "kick" that is only the 808 still ringing gets no cut; real drum hits keep theirs."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import drum_hits as dh
from tests.test_cut_808 import SR, _bass, _drums, _note


def _stems(bleed_at, kicks=(4.0,), in_mix=()):
    """An 808 at 1.0 and 2.0; ``bleed_at`` are drums-stem kicks the mix does not have, ``in_mix`` ones it has."""
    bass = _bass([(1.0, _note([50, 50], 0.8)), (2.0, _note([50, 50], 0.8))])
    drums = _drums([*kicks, *bleed_at, *in_mix])
    return drums, bass, _drums([*kicks, *in_mix]) + bass


def _labels(hits):
    return {round(float(t), 1): dh.label(k) for t, k in zip(hits["times"], hits["types"])}


def _drop(drums, bass, mix, gate=-5.0):
    hits = dh.classify(drums, SR)
    before = _labels(hits)
    out, rows = dh.drop_ringing_808(hits, dh.attacks_808(bass, SR), mix, bass, SR, gate)
    assert _labels(hits) == before  # the caller's hits are not modified
    return before, _labels(out), rows


def test_a_kick_the_mix_does_not_have_loses_its_label():
    before, after, rows = _drop(*_stems([1.4]))
    assert "K" in before[1.4] and "K" not in after[1.4]
    assert [r["time"] for r in rows] == pytest.approx([1.4], abs=0.02)
    assert rows[0]["since_808"] == pytest.approx(0.4, abs=0.03) and rows[0]["mean_rise_db"] < dh.RINGING_MEAN_RISE_DB
    assert after[4.0] == before[4.0]


def test_a_real_kick_over_a_ringing_808_stays():
    before, after, rows = _drop(*_stems([], in_mix=[1.4]))
    assert "K" in before[1.4] and after == before and rows == []


def test_no_808_ringing_nothing_dropped():
    _, bass, mix = _stems([])
    drums = _drums([3.3, 4.0])  # 3.3: the last 808 is long gone
    before, after, rows = _drop(drums, bass, mix)
    assert after == before and rows == []


def test_an_808_without_its_own_cut_drops_nothing():
    drums, bass, mix = _stems([1.4])
    before, after, rows = _drop(drums, bass, mix, gate=6.0)
    assert after == before and rows == []


def test_silence():
    hits = dh.classify(np.zeros(0, np.float32), SR)
    assert dh.drop_ringing_808(hits, [], np.zeros(0), np.zeros(0), SR, -5.0) == (hits, [])


def test_only_with_the_flag(tmp_path, monkeypatch, capsys):
    from src.ai import stems

    paths = {}
    for name, y in zip(("drums", "bass", "mix"), _stems([1.4])):
        paths[name] = str(tmp_path / f"{name}.wav")
        sf.write(paths[name], y, SR, subtype="FLOAT")
    monkeypatch.setattr(stems, "separate", lambda a, d: {**{k: paths[k] for k in ("drums", "bass")},
                                                         "other": paths["drums"], "vocals": paths["drums"]})
    base = ["--audio", paths["mix"], "--dry-run", "--hits", "kick", "--mode", "spikes", "--analyze-on", "drums"]
    cuts = {}
    for flag in ("--no-cut-808", "--cut-808"):
        assert cli.main([*base, flag]) == 0
        out = capsys.readouterr().out
        cuts[flag] = [float(x) for x in next(l for l in out.splitlines() if l.startswith("Cuts (")).split(": ")[1].split(", ")]
        assert ("only a ringing 808" in out) == (flag == "--cut-808")
    assert cuts["--no-cut-808"] == pytest.approx([1.4, 4.0], abs=0.03)
    assert cuts["--cut-808"] == pytest.approx([1.0, 2.0, 4.0], abs=0.03)
