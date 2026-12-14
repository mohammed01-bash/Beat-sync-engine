import numpy as np
import pytest
import soundfile as sf

from src.click_track import CLICK_GAIN, CLICK_SECONDS, SONG_GAIN, click_samples, write_click_track

SR = 22050


def _song(path, seconds=2.0, channels=1, amp=0.0):
    t = np.arange(int(seconds * SR)) / SR
    y = amp * np.sin(2 * np.pi * 110 * t)
    data = np.stack([y] * channels, axis=1) if channels > 1 else y
    sf.write(str(path), data, SR)
    return str(path)


def _onsets(y, thresh=0.05):
    """Sample indexes where |y| first rises above ``thresh`` after silence."""
    above = np.abs(y) > thresh
    idx = np.flatnonzero(above)
    if idx.size == 0:
        return []
    starts = [idx[0]] + [b for a, b in zip(idx[:-1], idx[1:]) if b - a > SR * 0.05]
    return starts


def test_clicks_land_on_cut_times(tmp_path):
    song = _song(tmp_path / "s.wav")
    out = write_click_track(song, [0.5, 1.0, 1.75], str(tmp_path / "c.wav"))
    y, sr = sf.read(out)
    assert sr == SR and y.ndim == 1 and y.size == 2 * SR
    starts = np.array(_onsets(y)) / SR
    assert starts == pytest.approx([0.5, 1.0, 1.75], abs=0.002)


def test_click_is_short_and_bounded():
    c = click_samples(SR)
    assert c.size == int(round(CLICK_SECONDS * SR))
    assert np.max(np.abs(c)) <= CLICK_GAIN + 1e-6


def test_stereo_and_level_preserved_without_clipping(tmp_path):
    song = _song(tmp_path / "s.wav", channels=2, amp=1.0)
    out = write_click_track(song, [0.25], str(tmp_path / "sub" / "c.wav"))
    y, _ = sf.read(out)
    assert y.shape == (2 * SR, 2)
    assert np.max(np.abs(y)) <= 1.0
    far = y[SR:, 0]  # no click here: song at -6 dB
    assert np.max(np.abs(far)) == pytest.approx(SONG_GAIN, abs=0.01)


def test_out_of_range_and_end_times_are_safe(tmp_path):
    song = _song(tmp_path / "s.wav", seconds=1.0)
    out = write_click_track(song, [-0.5, 0.999, 1.0, 5.0], str(tmp_path / "c.wav"))
    y, _ = sf.read(out)
    assert y.size == SR
    assert np.max(np.abs(y[:-100])) == 0.0  # only the truncated click near the end
    assert np.max(np.abs(y[-100:])) > 0.0


def test_no_cuts_writes_attenuated_song(tmp_path):
    out = write_click_track(_song(tmp_path / "s.wav", amp=0.8), [], str(tmp_path / "c.wav"))
    y, _ = sf.read(out)
    assert np.max(np.abs(y)) == pytest.approx(0.4, abs=0.01)
