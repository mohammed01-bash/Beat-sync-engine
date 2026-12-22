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


# ---- a kick struck again while the last one still rings (LAST_HITS_REPORT.md, step 2) ----------------


def _ringing(mid_rise, low=-1.0, mid=-5.0, high=-25.0, noise=-25.0):
    """An onset whose loud low band does not rise."""
    f = _features(0.5, mid=mid, high=high)
    f["low"]["post"][-1], f["mid"]["rise"][-1], f["noise"]["post"][-1] = low, mid_rise, noise
    return dh.classify_features(f)[0][-1]


@pytest.mark.parametrize("mid_rise, expected", [(17.1, {"kick"}), (21.8, {"kick"}), (6.3, set()), (-4.0, set())])
def test_a_kick_roll_over_a_ringing_low_end(mid_rise, expected):
    assert _ringing(mid_rise) == expected


def test_a_knock_alone_is_not_a_kick():
    assert _ringing(20.0, low=-13.0) == set()  # no low end under it
    assert _ringing(20.0, mid=-19.0) == set()  # bass movement: the mid band is far below the song's hits
    assert _ringing(20.0, high=0.0) == {"hat"}
    assert _ringing(20.0, noise=-1.0) == {"snare"}


def test_a_fast_kick_roll_is_found_in_audio():
    """A low end that rings through the whole roll, with only the knock marking each new hit."""
    t = np.arange(int(0.12 * SR)) / SR
    knock = 0.5 * np.sin(2 * np.pi * 300 * t) * np.exp(-t * 60) * np.minimum(1.0, t / 0.002)
    y = np.zeros(int(6 * SR))

    def ring(start, seconds):
        n = int(seconds * SR)
        fade = np.minimum(1.0, np.minimum(np.arange(n), n - np.arange(n)) / (0.004 * SR))
        y[int(start * SR):int(start * SR) + n] += 0.6 * fade * np.sin(2 * np.pi * 50 * np.arange(n) / SR)

    roll = [2.5 + 0.145 * k for k in range(4)]
    for start, seconds in ((0.5, 0.2), (1.5, 0.2), (2.5, 0.7)):
        ring(start, seconds)
    snare, hat = _noise(300, 7000, 0.15, 25, 1), _noise(7000, 15000, 0.1, 50, 2)
    for x, sound in [(x, knock) for x in [0.5, 1.5] + roll] + [(x, snare) for x in (1.0, 4.0)] + [(x, hat) for x in (4.5, 5.0)]:
        y[int(x * SR):int(x * SR) + sound.size] += 0.6 * sound
    h = dh.classify(y.astype(np.float32), SR)
    kicks = h["times"][["kick" in x for x in h["types"]]]
    assert all(np.min(np.abs(kicks - x)) < 0.03 for x in roll)
    assert not np.any(np.min(np.abs(kicks[:, None] - np.array([0.5, 1.5] + roll)), axis=1) > 0.03)  # and nothing else
