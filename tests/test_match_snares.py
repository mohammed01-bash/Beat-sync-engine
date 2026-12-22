"""--match-snares: the song's own snare relabelled when it missed a fixed band threshold; hats never are."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats

SR = 44100
SNARES = (0.5, 1.5, 2.5, 3.5)
HATS = (1.0, 2.0, 3.0, 4.0, 5.0)
LATE = 4.5  # the same snare, quieter


def _band_noise(lo, hi, seconds, decay, seed):
    n = int(seconds * SR)
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(spec, n)
    return y / np.abs(y).max() * np.exp(-np.arange(n) / SR * decay)


def _song(late_gain=0.5, hats=HATS, late=LATE):
    y = np.zeros(int(6 * SR))
    snare, hat = _band_noise(300, 7000, 0.15, 25, 1), _band_noise(7000, 15000, 0.1, 50, 2)
    for t, s, g in ([(t, snare, 0.9) for t in SNARES] + [(t, hat, 0.5) for t in hats] + [(late, snare, late_gain)]):
        i = int(t * SR)
        y[i:i + s.size] += g * s
    return y.astype(np.float32)


def _unlabel(hits, t, to=frozenset()):
    """What the fixed thresholds do to a borderline copy: no snare label."""
    i = int(np.argmin(np.abs(hits["times"] - t)))
    return {**hits, "types": [set(to) if k == i else s for k, s in enumerate(hits["types"])]}, i


@pytest.mark.parametrize("wrong", [set(), {"hat"}])
def test_a_copy_of_the_snare_is_relabelled_and_hats_are_not(wrong):
    y = _song()
    hits, i = _unlabel(dh.classify(y, SR), LATE, wrong)
    out = dh.match_snares(hits, y, SR)
    assert list(out["matched"]) == [i] and out["types"][i] == {"snare"}
    assert all("snare" in hits["types"][j] for j in out["matched"][i])
    for t in HATS:
        assert out["types"][int(np.argmin(np.abs(out["times"] - t)))] == {"hat"}
    assert hits["types"][i] == wrong  # the input is not modified


def test_nothing_to_relabel_returns_the_same_object():
    y = _song()
    hits = dh.classify(y, SR)
    assert dh.match_snares(hits, y, SR) is hits
    assert "matched" not in dh.classify(y, SR, snares_by_match=True)


def test_without_hats_to_compare_with_nothing_changes():
    y = _song(hats=(1.0,))
    hits, _ = _unlabel(dh.classify(y, SR), LATE)
    assert dh.match_snares(hits, y, SR) is hits


def test_one_sound_labelled_both_ways_is_ambiguous_and_left_alone():
    """Half of one sound labelled S, half H: it matches both groups, so there is no evidence for a snare."""
    y = _song(late=5.5)
    hits = dh.classify(y, SR)
    for t in (1.0, 2.0, 3.0, 4.0, 5.0):  # the real hats now carry both labels
        hits, _ = _unlabel(hits, t, {"snare"} if t in (1.0, 2.0) else {"hat"})
    assert dh.match_snares(hits, y, SR) is hits


def test_empty_input():
    hits = dh.classify(np.zeros(0, np.float32), SR, snares_by_match=True)
    assert hits["times"].size == 0 and "matched" not in hits


def test_matched_indices_survive_the_808_merge():
    y = _song()
    hits, i = _unlabel(dh.classify(y, SR), LATE)
    out = dh.match_snares(hits, y, SR)
    bass = np.zeros_like(y)
    t = np.arange(int(0.3 * SR)) / SR
    for at in (0.75, 1.75):  # 808s between the hits: new onsets shift the indices
        bass[int(at * SR):int(at * SR) + t.size] = 0.8 * np.sin(2 * np.pi * 50 * t) * np.exp(-6 * t)
    merged = dh.add_808(out, dh.band_features(y, SR, out["times"]), y, bass, SR)
    assert merged["added_808"] >= 1
    (k, js), = merged["matched"].items()
    assert merged["times"][k] == pytest.approx(out["times"][i]) and all("snare" in merged["types"][j] for j in js)


def _cuts(tmp_path, late_gain, matched=True):
    y = _song(late_gain)
    path = str(tmp_path / "s.wav")
    sf.write(path, y, SR, subtype="FLOAT")
    hits, i = _unlabel(dh.classify(y, SR), LATE)
    if matched:
        hits = dh.match_snares(hits, y, SR)
        assert "matched" in hits
    an = analyze_beats(path, mode="spikes", min_level_db=-5.0, drum_hits=hits, hit_types=["kick", "snare"], debug=True)
    return an, [t for t in an["cut_points"][1:-1] if abs(t - LATE) < 0.05]


def test_a_matched_snare_may_be_a_little_under_the_level_gate(tmp_path):
    # The song's snares peak at -4.55 dBFS, so all of them pass the -5 dB gate.
    an, late = _cuts(tmp_path, 0.9 * 10 ** (-2.0 / 20))  # 2 dB under the snares, below the gate
    assert len(late) == 1 and an["hits"]["matched"] == {"onsets": 1, "cuts": 1}
    assert [r["hit"] for r in an["debug"] if r["kept"] and abs(r["time"] - LATE) < 0.05] == ["S*"]
    assert any(l.startswith("Matched snares: 1") for l in cli.adaptive_summary(an))
    assert not _cuts(tmp_path, 0.9 * 10 ** (-2.0 / 20), matched=False)[1]
    assert not _cuts(tmp_path, 0.9 * 10 ** (-6.0 / 20))[1]  # clearly quieter: still dropped


def test_no_other_quiet_hit_passes_the_gate(tmp_path):
    an, _ = _cuts(tmp_path, 0.5)
    hats = [r for r in an["debug"] if min(abs(r["time"] - t) for t in HATS) < 0.05]
    assert hats and not any(r["kept"] for r in hats)


def test_flag_is_off_by_default_and_reaches_the_classifier(tmp_path, monkeypatch):
    from src.ai import stems

    path = str(tmp_path / "s.wav")
    sf.write(path, _song(), SR, subtype="FLOAT")
    monkeypatch.setattr(stems, "separate", lambda a, d: {k: path for k in ("drums", "bass", "other", "vocals")})
    seen = []
    real = dh.classify
    monkeypatch.setattr(dh, "classify", lambda *a, **k: seen.append(k) or real(*a, **k))
    base = ["--audio", path, "--dry-run", "--mode", "spikes", "--hits", "snare"]
    assert cli.main(base) == 0 and cli.main(base + ["--match-snares"]) == 0
    assert seen == [{}, {"snares_by_match": True}]
    assert cli.parse_args(["--audio", "a", "--dry-run", "--auto"]).match_snares is False
