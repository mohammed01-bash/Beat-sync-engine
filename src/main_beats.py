"""--main-beats: of the cuts --auto keeps, only the ones on the song's tracked beats (and whole rolls).

Works on real hits only: it chooses among them and never places a cut on a beat without one.
Thresholds were measured on 46 songs, see MAIN_BEATS_REPORT.md.
"""

from __future__ import annotations

import numpy as np

ON_BEAT_SECONDS = 0.07  # a hit this close to a beat (after the offset) is on it
ROLL_GAP_SECONDS = 0.2  # hits at most this far apart ...
ROLL_MIN_HITS = 4  # ... and at least this many in a row are a roll

# Does the grid fit the song? Measured on the beats that have a strong kick/snare near them.
FIT_NEAR_SECONDS = 0.1  # near: this close to the beat, before the offset is known
FIT_MIN_HITS = 4  # fewer beats with a hit say nothing (songs that fit: 5 or more; the one that doesn't: 3)
FIT_SPREAD_SECONDS = 0.016  # median distance from the offset (songs: <= 0.013; wrong tempo: mostly >= 0.025)
FIT_REGULAR_SHARE = 0.7  # this share of the beat gaps must be regular (songs that fit: >= 0.91; LoVibe: 0.34)
FIT_GAP_TOLERANCE = 0.2  # regular: within this many periods of 1, 2, 3 ... periods (a missed beat is no error)


def fit_grid(beats, strong) -> dict:
    """How the tracked ``beats`` fit the times of the song's ``strong`` kicks and snares.

    Returns ``offset`` (median of nearest strong hit minus beat, in seconds:
    negative when the grid is late), ``hits`` (beats with a strong hit near
    them), ``spread`` (median distance from the offset), ``regular`` (share of
    regular beat gaps) and ``misfit``: ``None``, or why the grid can't be used.
    """
    beats, strong = np.sort(np.asarray(beats, float)), np.asarray(strong, float)
    out = {"offset": 0.0, "hits": 0, "spread": None, "regular": None, "misfit": None}
    if beats.size < 2:
        return {**out, "misfit": "no beats tracked"}
    gaps = np.diff(beats) / np.median(np.diff(beats))
    out["regular"] = float(np.mean(np.abs(gaps - np.maximum(np.round(gaps), 1)) <= FIT_GAP_TOLERANCE))
    near = np.zeros(0)
    if strong.size:
        away = strong[None, :] - beats[:, None]
        near = away[np.arange(beats.size), np.abs(away).argmin(axis=1)]
        near = near[np.abs(near) <= FIT_NEAR_SECONDS]
    out["hits"] = int(near.size)
    if near.size:
        out["offset"] = float(np.median(near))
        out["spread"] = float(np.median(np.abs(near - out["offset"])))
    if out["regular"] < FIT_REGULAR_SHARE:
        out["misfit"] = f"the tracked beats are irregular (only {out['regular']:.0%} of their gaps are even)"
    elif near.size < FIT_MIN_HITS:
        out["misfit"] = f"only {near.size} tracked beats have a kick or snare on them"
    elif out["spread"] > FIT_SPREAD_SECONDS:
        out["misfit"] = f"the hits are scattered around the beats (+/-{out['spread'] * 1000:.0f} ms)"
    return out


def snare_limit(levels) -> float:
    """Level limit for snare-only hits on a beat, from the ``levels`` (dBFS) of all the song's snare-only hits.

    The same rule as the song's kick/snare limit (``song_level_limit``: P90 - 4 dB,
    never below -12), measured without the kicks, which are often much louder.
    """
    from src.auto_settings import song_level_limit

    return song_level_limit(levels)[0]


def in_rolls(times) -> np.ndarray:
    """Mask of the sorted ``times`` that belong to a roll."""
    times = np.asarray(times, float)
    out = np.zeros(times.size, bool)
    start = 0
    for i in range(1, times.size + 1):
        if i == times.size or times[i] - times[i - 1] > ROLL_GAP_SECONDS + 1e-6:
            out[start:i] = i - start >= ROLL_MIN_HITS
            start = i
    return out


def nearest_beat(times, beats) -> tuple[np.ndarray, np.ndarray]:
    """``(index, on_beat)``: the beat nearest to each time and whether it is within ``ON_BEAT_SECONDS``."""
    away = np.abs(np.asarray(times, float)[:, None] - np.asarray(beats, float)[None, :])
    index = away.argmin(axis=1)
    return index, away[np.arange(index.size), index] <= ON_BEAT_SECONDS + 1e-9


def pick(times, levels, beats) -> tuple[np.ndarray, np.ndarray, set[int]]:
    """``(keep, roll, used)`` for hits at the sorted ``times``; ``beats`` already carry the offset.

    A whole roll stays. Of the other hits each beat keeps the loudest one on
    it. ``used`` are the beats that have a hit.
    """
    roll = in_rolls(times)
    keep = roll.copy()
    if not roll.size:
        return keep, roll, set()
    index, on = nearest_beat(times, beats)
    used = {int(b) for b in index[roll & on]}
    for i in sorted(np.flatnonzero(on & ~roll), key=lambda i: -levels[i]):
        if int(index[i]) not in used:
            used.add(int(index[i]))
            keep[i] = True
    return keep, roll, used
