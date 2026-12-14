"""Audio-only sync check: the song with a short click mixed in at every cut."""

from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

CLICK_FREQ_HZ = 2000.0
CLICK_SECONDS = 0.02
CLICK_DECAY = 200.0  # exponential decay rate (1/s)
SONG_GAIN = 0.5  # -6 dB so song + click (peak 0.5) never exceeds full scale
CLICK_GAIN = 0.5


def click_samples(sr: int) -> np.ndarray:
    """A short decaying sine burst (``CLICK_SECONDS`` long, peak ``CLICK_GAIN``)."""
    t = np.arange(max(1, int(round(CLICK_SECONDS * sr)))) / sr
    return (CLICK_GAIN * np.sin(2 * np.pi * CLICK_FREQ_HZ * t) * np.exp(-CLICK_DECAY * t)).astype(np.float32)


def write_click_track(audio_path: str, cut_times, out_path: str) -> str:
    """Write ``audio_path`` (native rate and channels, -6 dB) with a click at each time.

    Times outside ``[0, duration)`` are ignored; a click near the end is
    truncated. The result is 16-bit PCM WAV and never clips.
    """
    y, sr = librosa.load(audio_path, sr=None, mono=False)
    y = np.atleast_2d(y).astype(np.float32) * SONG_GAIN  # (channels, samples)
    click = click_samples(sr)
    n = y.shape[1]
    for t in cut_times:
        start = int(round(float(t) * sr))
        if start < 0 or start >= n:
            continue
        end = min(n, start + click.size)
        y[:, start:end] += click[: end - start]
    np.clip(y, -1.0, 1.0, out=y)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), y.T, sr, subtype="PCM_16", format="WAV")
    return str(out)
