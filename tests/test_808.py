"""808 kicks: the bass stem (or the low band of drums + bass) counts as kick hits for --hits."""

import numpy as np
import pytest

import main as cli
from src import drum_hits as dh
from src.audio_analyzer import analyze_beats
from tests.test_drum_hits import SR, _drums, _hat, _snare

BEATS = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5]


def _808(seconds=0.45):
    t = np.arange(int(seconds * SR)) / SR
    return np.sin(2 * np.pi * 48 * t) * np.exp(-t * 4) * np.minimum(1.0, t / 0.003)


def _place(y, sound, t, gain=1.0):
    i = int(round(t * SR))
    y[i:i + sound.size] += gain * sound[: y.size - i]


def _stems(bass_times=(0.5, 1.5, 2.5, 3.5), seconds=5.0, bleed=0.0, snares=(1.0, 2.0, 3.0, 4.0)):
    """Drums stem: hats on every 8th, snares; bass stem: 808 notes. ``bleed``: 808 copy in the drums stem."""
    rng = np.random.default_rng(5)
    drums, bass = np.zeros(int(seconds * SR)), np.zeros(int(seconds * SR))
    for t in np.arange(0.5, seconds - 0.3, 0.25):
        _place(drums, _hat(rng), t, 0.3)
    for t in snares:
        _place(drums, _snare(rng), t)
    for t in bass_times:
        _place(bass, _808(), t, 0.8)
    drums += bleed * bass
    return drums.astype(np.float32), bass.astype(np.float32)


def _kick_at(hits, t, tol=0.03):
    i = np.flatnonzero(np.abs(hits["times"] - t) <= tol)
    return any("kick" in hits["types"][j] for j in i), any(bool(hits.get("k808", [False] * 999)[j]) for j in i)


def test_808_attacks_in_the_bass_stem_become_kicks():
    drums, bass = _stems()
    hits = dh.classify(drums, SR, bass)
    for t in (0.5, 1.5, 2.5, 3.5):
        assert _kick_at(hits, t) == (True, True)
    assert hits["added_808"] + int(hits["k808"].sum()) >= 4
    assert not any("kick" in s for t, s in zip(hits["times"], hits["types"]) if abs(t - 1.0) < 0.03)


def test_sustained_808_without_a_new_attack_is_not_a_kick():
    drums, bass = _stems(bass_times=())
    t = np.arange(int(4.0 * SR)) / SR
    note = 0.8 * np.sin(2 * np.pi * 48 * t) * np.minimum(1.0, t / 0.003)
    bass[int(0.5 * SR):int(0.5 * SR) + note.size] += note.astype(np.float32)
    hits = dh.classify(drums, SR, bass)
    kicks = [t for t, s in zip(hits["times"], hits["types"]) if "kick" in s]
    assert all(abs(k - 0.5) < 0.05 for k in kicks)  # only the note's start


def test_808_bleed_in_the_drums_stem_is_not_a_kick_and_snares_stay_snares():
    drums, bass = _stems(bleed=0.01)
    plain = dh.classify(drums, SR)
    hits = dh.classify(drums, SR, bass)
    assert hits["bleed_kicks"] >= 1 and plain is not hits
    for t in (1.0, 2.0, 3.0, 4.0):  # snares: no 808 there, so no kick either
        i = np.flatnonzero(np.abs(hits["times"] - t) <= 0.03)
        assert i.size and all("kick" not in hits["types"][j] for j in i)
        assert any("snare" in hits["types"][j] for j in i)


def test_real_kicks_win_and_the_result_is_unchanged():
    drums = _drums()  # kicks at 0.5, 1.5, 2.5, 3.5, 4.5
    bass = np.zeros_like(drums)
    for t in (0.5, 1.5, 2.5, 3.5, 4.5):  # 808 layered under every kick
        _place(bass, _808(0.3), t, 0.5)
    plain = dh.classify(drums, SR)
    hits = dh.classify(drums, SR, bass.astype(np.float32))
    assert "k808" not in hits
    assert np.array_equal(hits["times"], plain["times"]) and hits["types"] == plain["types"]


def test_silent_bass_stem_changes_nothing():
    drums = _drums()
    hits = dh.classify(drums, SR, np.zeros_like(drums))
    assert "k808" not in hits and hits["types"] == dh.classify(drums, SR)["types"]


def _song(tmp_path, seconds=5.0):
    import soundfile as sf

    p = tmp_path / "song.wav"
    sf.write(str(p), (0.1 * np.random.default_rng(1).standard_normal(int(seconds * SR))).astype(np.float32), SR)
    return str(p)


def test_808_kicks_cut_and_show_in_the_hit_column(tmp_path):
    drums, bass = _stems()
    hits = dh.classify(drums, SR, bass)
    beats = {"bpm": 120.0, "beats": BEATS, "downbeats": [], "tracker": "beatthis"}
    an = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits, hit_types=["kick", "snare"], debug=True)
    cuts = an["cut_points"][1:-1]
    for t in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0):
        assert min(abs(c - t) for c in cuts) <= 0.04
    labels = {round(r["time"], 1): r["hit"] for r in an["debug"] if r["kept"]}
    assert labels[0.5].startswith("K808") and "S" in labels[1.0].split("+")
    k = an["hits"]["k808"]
    assert k["cuts"] == 4 and k["onsets"] >= 4
    line = [l for l in cli.adaptive_summary(an) if l.startswith("808")]
    assert line and "cuts on 808 kicks 4" in line[0]


def test_no_808_key_means_no_808_output(tmp_path):
    hits = dh.classify(_drums(), SR)
    beats = {"bpm": 120.0, "beats": BEATS, "downbeats": [], "tracker": "beatthis"}
    an = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits, hit_types=["kick"], debug=True)
    assert "k808" not in an["hits"]
    assert not any("808" in (r.get("hit") or "") for r in an["debug"])
    assert not any(l.startswith("808") for l in cli.adaptive_summary(an))


@pytest.mark.parametrize("n", [0, 10])
def test_low_attacks_empty_input(n):
    t, s, lv = dh.low_attacks(np.zeros(n, dtype=np.float32), SR)
    assert t.size == s.size == lv.size == 0



def _fake_attacks(monkeypatch, times):
    t = np.asarray(times, float)
    monkeypatch.setattr(dh, "low_attacks", lambda y, sr: (t, np.ones(t.size), np.zeros(t.size)))


def _kick_times(hits):
    return [round(float(t), 3) for t, s in zip(hits["times"], hits["types"]) if "kick" in s]


def test_one_swelling_808_note_is_one_kick(monkeypatch):
    """A second low attack 55-80 ms after the first is the same 808 note swelling again, not a second kick."""
    drums, bass = _stems(bass_times=(0.5, 1.5, 2.5, 3.5))
    _fake_attacks(monkeypatch, [0.5, 0.56, 1.5, 1.578, 2.5, 3.5, 3.555])
    hits = dh.classify(drums, SR, bass)
    kicks = _kick_times(hits)
    for t in (0.5, 1.5, 2.5, 3.5):
        assert min(abs(k - t) for k in kicks) < 0.005
    for t in (0.56, 1.578, 3.555):  # the swell of the same note
        assert min(abs(k - t) for k in kicks) > 0.04


def test_808_notes_a_16th_apart_stay_two_kicks(monkeypatch):
    drums, bass = _stems(bass_times=(0.5, 1.5))
    _fake_attacks(monkeypatch, [0.5, 0.6, 1.5, 1.7])  # 100 ms apart: two notes
    kicks = _kick_times(dh.classify(drums, SR, bass))
    for t in (0.5, 0.6, 1.5, 1.7):
        assert min(abs(k - t) for k in kicks) < 0.005
