"""Vocal-aware cuts: move cuts out of sung words into nearby gaps (vocals stem, energy-based)."""

from __future__ import annotations

import librosa
import numpy as np
from scipy.ndimage import maximum_filter1d

FRAME_SECONDS = 0.01  # activity resolution (hop)
WINDOW_SECONDS = 0.03  # RMS window
RELATIVE_DB = 30.0  # active: within this of the stem's 95th-percentile frame level
ABSOLUTE_FLOOR_DB = -50.0  # ... and above this absolute level (dBFS)
DIP_DB = 8.0  # ... and less than this below the local peak (a dip this deep is a word gap)
LOCAL_SECONDS = 0.25  # local peak: max level within +/- this
MIN_GAP_SECONDS = 0.04  # shorter silences inside a word are not gaps
MIN_BURST_SECONDS = 0.03  # shorter active blips (bleed, clicks) are ignored
GAP_MARGIN_SECONDS = 0.01  # land at least this far inside a gap
DEFAULT_SHIFT_MAX = 0.08
MODES = ("off", "shift", "strict")


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """``[(start, end), ...]`` index runs where ``mask`` is true (end exclusive)."""
    edges = np.diff(np.concatenate([[0], mask.astype(int), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def activity_from_levels(level_db: np.ndarray, frame_seconds: float = FRAME_SECONDS) -> np.ndarray:
    """Boolean singing activity per frame from frame levels (dBFS).

    Active when above ``ABSOLUTE_FLOOR_DB``, above the 95th-percentile
    level minus ``RELATIVE_DB``, and less than ``DIP_DB`` below the local
    peak (max within +/- ``LOCAL_SECONDS``), so the short dips between words
    of connected singing count as gaps; then active blips shorter than
    ``MIN_BURST_SECONDS`` are removed and silences shorter than
    ``MIN_GAP_SECONDS`` are filled (they are inside a word).
    """
    if level_db.size == 0:
        return np.zeros(0, dtype=bool)
    ref = float(np.percentile(level_db, 95))
    local = maximum_filter1d(level_db, size=2 * int(round(LOCAL_SECONDS / frame_seconds)) + 1, mode="nearest")
    active = (level_db > max(ABSOLUTE_FLOOR_DB, ref - RELATIVE_DB)) & (level_db > local - DIP_DB)
    min_burst = max(1, int(round(MIN_BURST_SECONDS / frame_seconds)))
    min_gap = max(1, int(round(MIN_GAP_SECONDS / frame_seconds)))
    for a, b in _runs(active):
        if b - a < min_burst:
            active[a:b] = False
    for a, b in _runs(~active):
        if b - a < min_gap and a > 0 and b < active.size:
            active[a:b] = True
    return active


def vocal_activity(vocals_path: str) -> tuple[np.ndarray, float]:
    """``(active, frame_seconds)`` for a vocals stem; frame ``i`` covers ``i * frame_seconds``."""
    y, sr = librosa.load(vocals_path, sr=22050, mono=True)
    hop = int(round(FRAME_SECONDS * sr))
    win = int(round(WINDOW_SECONDS * sr))
    rms = librosa.feature.rms(y=y, frame_length=win, hop_length=hop, center=True)[0]
    return activity_from_levels(20 * np.log10(np.maximum(rms, 1e-6))), FRAME_SECONDS


def _is_active(active: np.ndarray, frame_seconds: float, t: float) -> bool:
    i = int(round(t / frame_seconds))
    return 0 <= i < active.size and bool(active[i])


def nearest_gap_time(active: np.ndarray, frame_seconds: float, t: float, shift_max: float) -> float | None:
    """Closest time to ``t`` (within ``shift_max``) at least ``GAP_MARGIN_SECONDS`` inside a gap."""
    best = None
    for a, b in _runs(~active):
        start, end = a * frame_seconds, b * frame_seconds  # gap covers [start, end)
        margin = min(GAP_MARGIN_SECONDS, 0.5 * (end - start))
        lo, hi = start + margin, end - margin
        if b >= active.size:  # trailing silence runs to the end of the song
            hi = max(hi, end)
        if a == 0:
            lo = min(lo, start)
        cand = min(max(t, lo), hi)
        if abs(cand - t) <= shift_max + 1e-9 and (best is None or abs(cand - t) < abs(best - t)):
            best = cand
    return best


def adjust_cuts(cut_points: list[float], active: np.ndarray, frame_seconds: float,
                shift_max: float = DEFAULT_SHIFT_MAX, mode: str = "shift",
                min_interval: float = 0.0) -> tuple[list[float], list[dict]]:
    """Move interior cuts that fall on singing into the nearest gap within ``shift_max``.

    Each interior cut gets one report row ``{time, new_time, action}``:
    ``clear`` (not on singing), ``shifted`` (moved into a gap), ``kept``
    (on singing, no reachable gap; ``mode="shift"``) or ``dropped`` (same,
    ``mode="strict"``). A shift never moves a cut to or past its neighbours
    nor closer than ``min_interval`` to the previous kept cut; when it would,
    the cut counts as having no reachable gap. ``0.0`` and the end stay.
    """
    if mode not in MODES or mode == "off":
        raise ValueError(f"mode must be 'shift' or 'strict', got {mode!r}")
    if not (np.isfinite(shift_max) and shift_max >= 0):
        raise ValueError("shift_max must be a finite number >= 0")
    interior = list(cut_points[1:-1])
    end = cut_points[-1]
    out = [cut_points[0]]
    rows = []
    for i, t in enumerate(interior):
        nxt = interior[i + 1] if i + 1 < len(interior) else end
        if not _is_active(active, frame_seconds, t):
            out.append(t)
            rows.append({"time": t, "new_time": t, "action": "clear"})
            continue
        g = nearest_gap_time(active, frame_seconds, t, shift_max)
        if g is not None:
            g = round(g, 6)
            if not (out[-1] < g < nxt) or (g - out[-1] < min_interval and t - out[-1] >= min_interval) \
                    or g >= end:
                g = None
        if g is not None:
            out.append(g)
            rows.append({"time": t, "new_time": g, "action": "shifted"})
        elif mode == "strict":
            rows.append({"time": t, "new_time": None, "action": "dropped"})
        else:
            out.append(t)
            rows.append({"time": t, "new_time": t, "action": "kept"})
    out.append(end)
    return out, rows


def apply_to_analysis(analysis: dict, vocals_path: str, mode: str, shift_max: float,
                      min_interval: float | None = None) -> dict:
    """Adjust ``analysis["cut_points"]`` in place; debug rows follow; adds ``vocal_cuts`` rows."""
    active, frame = vocal_activity(vocals_path)
    cuts, rows = adjust_cuts(analysis["cut_points"], active, frame, shift_max, mode, min_interval or 0.0)
    analysis["cut_points"] = cuts
    analysis["clip_count"] = len(cuts) - 1
    analysis["vocal_cuts"] = rows
    analysis["vocal_activity_ratio"] = round(float(active.mean()) if active.size else 0.0, 4)
    moved = {round(r["time"], 6): r for r in rows if r["action"] in ("shifted", "dropped")}
    for row in analysis.get("debug") or []:
        r = moved.get(round(row["time"], 6)) if row.get("kept") else None
        if r is None:
            continue
        if r["action"] == "shifted":
            row["time"], row["reason"] = r["new_time"], f"vocal gap {r['new_time'] - r['time']:+.3f}"
        else:
            row["kept"], row["reason"] = False, "on vocals"
    return analysis
