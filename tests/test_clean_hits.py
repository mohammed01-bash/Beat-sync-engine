"""Wrong kick and snare labels: hats over a ringing low end, and offbeat hats labelled as snares."""

import numpy as np
import pytest

from src import drum_hits as dh


def _features(low_rise, mid=-30.0, high=0.0):
    """One tested hit after ten loud reference hits (P90 = 0 dB in every band)."""
    def band(post, rise):
        return {"post": np.array([0.0] * 10 + [post]), "rise": np.array([40.0] * 10 + [rise])}
    return {"low": band(-5.0, low_rise), "mid": band(mid, 30.0), "noise": band(-1.0, 30.0), "high": band(high, 30.0)}


@pytest.mark.parametrize("rise,expected", [(3.2, {"hat"}), (4.9, {"hat"}), (9.4, {"kick", "hat"}), (45.0, {"kick", "hat"})])
def test_a_hat_over_a_ringing_low_end_is_not_a_kick(rise, expected):
    assert dh.classify_features(_features(rise))[0][-1] == expected


def test_the_larger_rise_is_only_asked_of_kicks_with_a_hat():
    assert dh.classify_features(_features(4.3, high=-30.0))[0][-1] == {"kick"}  # nothing else explains this hit
    assert dh.classify_features(_features(4.3, mid=0.0))[0][-1] == {"kick", "snare"}


SR = 44100
BACKBEATS, HATS = (0.5, 1.5, 2.5, 3.5), (1.0, 2.0, 3.0, 4.0)
ODD = 4.5  # the S-only hit under test


def _noise(lo, hi, seconds, decay, seed):
    n = int(seconds * SR)
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(spec, n)
    return y / np.abs(y).max() * np.exp(-np.arange(n) / SR * decay)


def _song(odd, backbeats=BACKBEATS, hats=HATS):
    """Audio plus labels as the band thresholds would give them, with an S-only hit (``odd`` sound) at ODD."""
    snare, hat = _noise(300, 5000, 0.15, 25, 1), _noise(1500, 15000, 0.1, 40, 2)
    y = np.zeros(int(6 * SR))
    events = [(t, snare, {"kick", "snare"}) for t in backbeats] + [(t, hat, {"hat"}) for t in hats]
    events = sorted(events + [(ODD, {"hat": hat, "snare": snare}[odd], {"snare"})], key=lambda e: e[0])
    for t, sound, _ in events:
        i = int(t * SR)
        y[i:i + sound.size] += 0.8 * sound
    hits = {"times": np.array([t for t, _, _ in events]), "types": [set(k) for _, _, k in events]}
    return hits, y.astype(np.float32)


def test_a_hat_labelled_snare_becomes_a_hat():
    hits, y = _song("hat")
    out = dh.drop_false_snares(hits, y, SR)
    assert out["types"][-1] == {"hat"} and out["types"][:-1] == hits["types"][:-1]
    assert hits["types"][-1] == {"snare"}  # the input is not modified


def test_a_real_snare_without_a_kick_stays():
    hits, y = _song("snare")
    assert dh.drop_false_snares(hits, y, SR) is hits


@pytest.mark.parametrize("kw", [{"backbeats": BACKBEATS[:2]}, {"hats": HATS[:2]}])
def test_too_few_hats_or_backbeats_to_compare_with(kw):
    hits, y = _song("hat", **kw)
    assert dh.drop_false_snares(hits, y, SR) is hits


def test_classify_drops_false_snares_before_matching(monkeypatch):
    order = []
    monkeypatch.setattr(dh, "drop_false_snares", lambda h, y, sr: order.append("drop") or h)
    monkeypatch.setattr(dh, "match_snares", lambda h, y, sr: order.append("match") or h)
    _, y = _song("hat")
    dh.classify(y, SR)
    dh.classify(y, SR, snares_by_match=True)
    assert order == ["drop", "drop", "match"]


def test_silence_has_no_false_snares():
    assert dh.classify(np.zeros(0, np.float32), SR)["times"].size == 0
