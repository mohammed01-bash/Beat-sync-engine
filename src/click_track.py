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
# --hits: one pitch per drum type so the classification can be heard; other cuts keep CLICK_FREQ_HZ.
KIND_FREQ_HZ = {"kick": 300.0, "snare": 1000.0, "hat": 5000.0}


def click_samples(sr: int, freq: float = CLICK_FREQ_HZ) -> np.ndarray:
    """A short decaying sine burst (``CLICK_SECONDS`` long, peak ``CLICK_GAIN``) at ``freq`` Hz."""
    t = np.arange(max(1, int(round(CLICK_SECONDS * sr)))) / sr
    return (CLICK_GAIN * np.sin(2 * np.pi * freq * t) * np.exp(-CLICK_DECAY * t)).astype(np.float32)


def write_click_track(audio_path: str, cut_times, out_path: str, kinds=None) -> str:
    """Write ``audio_path`` (native rate and channels, -6 dB) with a click at each time.

    ``kinds`` (optional, one per time: ``kick``/``snare``/``hat``/``None``)
    picks each click's pitch from ``KIND_FREQ_HZ`` (``None``: the default
    pitch). Times outside ``[0, duration)`` are ignored; a click near the
    end is truncated. The result is 16-bit PCM WAV and never clips.
    """
    y, sr = librosa.load(audio_path, sr=None, mono=False)
    y = np.atleast_2d(y).astype(np.float32) * SONG_GAIN  # (channels, samples)
    cut_times = list(cut_times)
    if kinds is not None and len(kinds) != len(cut_times):
        raise ValueError("kinds must have one entry per cut time")
    clicks = {None: click_samples(sr)}
    for k in set(kinds or []):
        if k is not None:
            clicks[k] = click_samples(sr, KIND_FREQ_HZ[k])
    n = y.shape[1]
    for i, t in enumerate(cut_times):
        click = clicks[kinds[i] if kinds is not None else None]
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
