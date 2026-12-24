"""Beat detection and cut-point generation."""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np

MODES = ("beats", "spikes", "drops")
TARGETS = ("full", "bass")
CUT_ON = ("beats", "downbeats")
BEATS_PER_BAR = 4  # librosa downbeat estimate: one downbeat every 4 beats
DOWNBEAT_TOLERANCE = 0.07  # debug: a candidate this close to a downbeat is marked
HOP_LENGTH = 512

# Peak-picking windows (in onset-envelope frames) for spike detection.
SPIKE_PEAK_PICK = {"pre_max": 3, "post_max": 3, "pre_avg": 10, "post_avg": 10, "delta": 0.05, "wait": 1}

# Drop-section detection on the smoothed 20-150 Hz bass loudness curve.
DROP_BAND_HZ = (20.0, 150.0)
DROP_SMOOTH_SECONDS = 3.0  # ~1.5 bars at 120 BPM
DROP_HIGH_THRESHOLD = 0.6  # normalized level a drop must reach and hold
DROP_MIN_JUMP = 0.35  # rise over the quietest point of the preceding build-up
DROP_LOOKBACK_SECONDS = 8.0  # how far back to search for the build-up
DROP_MIN_SECONDS = 2.0  # shorter elevated passages are not drops

# Peak-level gate for spikes/drops candidates.
DEFAULT_MIN_LEVEL_DB = -4.0
DEFAULT_SNARE_MIN_DB = -2.0  # --snares: minimum peak level (dBFS)
DEFAULT_SNARE_BASS_MIN = 0.18  # --snares: normalized bass band, lower bound
DEFAULT_SNARE_BASS_MAX = 0.35  # --snares: normalized bass band, upper bound
DEFAULT_SNARE_AFTER_MIN = 0.14  # --snares: timing window after a kept kick, lower bound (s)
DEFAULT_SNARE_AFTER_MAX = 0.23  # --snares: timing window after a kept kick, upper bound (s)
SNARE_AFTER_TAG = "snare after kick"
LEVEL_WINDOW_SECONDS = 0.03  # +/- window around each candidate for its peak |y|
LEVEL_FLOOR_DB = -120.0  # reported level for digital silence

# STFT used for the 20-150 Hz bass band (no mel filterbank).
BASS_N_FFT = 2048

# Section-adaptive pacing for ``mode="drops"``.
DROP_SLOW_BEAT_STEP = 4  # outside drops: cut every 4 beats
DROP_FAST_BEAT_STEP = 0.5  # inside drops: cut every half-beat
DROP_OUTSIDE_MIN_INTERVAL = 0.25
DROP_INSIDE_MIN_INTERVAL = 0.12


@dataclass
class _Candidate:
    """A potential cut. ``time`` is the detection time (before ``beat_offset``)."""

    time: float
    onset: float = 0.0  # onset strength normalized to the track's peak
    level_db: float = LEVEL_FLOOR_DB  # peak |y| in dBFS within +/- LEVEL_WINDOW_SECONDS
    bass: float = 0.0  # raw 20-150 Hz STFT magnitude normalized to the track's peak
    gap: float = 0.0  # minimum spacing from the previous kept cut
    hard: bool = False  # drop-start cut: kept if it passes min_level_db, evicts closer soft cuts
    energy_gated: bool = True  # subject to min_energy (never for hard cuts)
    reason: str | None = None  # None = kept, else why it was dropped
    tag: str | None = None  # why a kept candidate was kept by a secondary rule (e.g. "snare")
    cut_time: float = 0.0  # time after beat_offset
    downbeat: bool = False  # lies on (or within DOWNBEAT_TOLERANCE of) a downbeat
    sub: int = 0  # --subdivide: k for the k-th inserted point after a beat (0 = on the beat)
    snap_ms: float = 0.0  # --snap-to-onset: how far the kept cut was moved (milliseconds)
    strength: float | None = None  # --gate relative: drum strength (onset + level) on the gate source
    lead: int = 0  # --lead-frames: frames the kept cut was actually moved earlier
    hit: str | None = None  # --hits: drum types within the hit window, e.g. "K+S" ("" = none)
    hit_kind: str | None = None  # --hits: chosen type of the hit a kept cut snapped to
    hit_index: int | None = None  # --hits: drum onset assigned to this candidate (one candidate per onset)


def _onset_envelope(y_percussive: np.ndarray, sr: int) -> np.ndarray:
    """Full-spectrum onset strength of the percussive component."""
    return librosa.onset.onset_strength(y=y_percussive, sr=sr, hop_length=HOP_LENGTH)


def _global_normalize(onset_env: np.ndarray) -> np.ndarray:
    """Divide by the global peak; silent audio (all zeros) stays all zeros."""
    if onset_env.size == 0:
        return onset_env.astype(float)
    return onset_env / (float(onset_env.max()) + 1e-8)


def _peak_levels_db(y: np.ndarray, sr: int, times) -> np.ndarray:
    """``20*log10(max |y|)`` within +/- ``LEVEL_WINDOW_SECONDS`` of each time (floored)."""
    times = np.asarray(times, dtype=float)
    out = np.full(times.size, LEVEL_FLOOR_DB)
    if y.size == 0:
        return out
    half = int(round(LEVEL_WINDOW_SECONDS * sr))
    abs_y = np.abs(y)
    floor = 10.0 ** (LEVEL_FLOOR_DB / 20.0)
    for i, t in enumerate(times):
        c = int(round(t * sr))
        lo, hi = max(c - half, 0), min(c + half + 1, y.size)
        if hi > lo:
            out[i] = 20.0 * np.log10(max(float(abs_y[lo:hi].max()), floor))
    return out


def _bass_band(y: np.ndarray, sr: int) -> np.ndarray:
    """Frame-level 20-150 Hz magnitude from STFT bins (``HOP_LENGTH`` frames, no mel filterbank)."""
    n_fft = min(BASS_N_FFT, max(16, 2 ** int(np.floor(np.log2(max(y.size, 16))))))
    spec = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=HOP_LENGTH))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    low, high = DROP_BAND_HZ
    mask = (freqs >= low) & (freqs <= high)
    if not mask.any():  # resolution too coarse: use the first non-DC bin
        mask[min(1, freqs.size - 1)] = True
    return np.sqrt(np.mean(spec[mask] ** 2, axis=0))


def _bass_onset_envelope(y_percussive: np.ndarray, sr: int) -> np.ndarray:
    """Onset strength of the percussive 20-150 Hz STFT bins only (no mel filterbank).

    Spectral flux of the log-magnitude bass bins, so vocals and hi-hats above
    150 Hz cannot create onsets.
    """
    n_fft = min(BASS_N_FFT, max(16, 2 ** int(np.floor(np.log2(max(y_percussive.size, 16))))))
    spec = np.abs(librosa.stft(y_percussive, n_fft=n_fft, hop_length=HOP_LENGTH))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    low, high = DROP_BAND_HZ
    mask = (freqs >= low) & (freqs <= high)
    if not mask.any():
        mask[min(1, freqs.size - 1)] = True
    s_db = librosa.amplitude_to_db(spec[mask], ref=np.max)
    return librosa.onset.onset_strength(S=s_db, sr=sr, hop_length=HOP_LENGTH)


def _smooth(curve: np.ndarray, sr: int) -> np.ndarray:
    """Centered ``DROP_SMOOTH_SECONDS`` moving average, renormalized at the edges."""
    width = max(1, int(round(DROP_SMOOTH_SECONDS * sr / HOP_LENGTH)))
    kernel = np.ones(width)
    num = np.convolve(curve, kernel, mode="same")
    den = np.convolve(np.ones_like(curve), kernel, mode="same")
    return num / np.maximum(den, 1e-12)


def _frame_values(env: np.ndarray, times, sr: int) -> np.ndarray:
    """Sample a frame-level envelope at the given times (0 for an empty envelope)."""
    times = np.asarray(times, dtype=float)
    if env.size == 0:
        return np.zeros(times.size)
    # round (not floor) so frame -> time -> frame round-trips exactly
    frames = np.clip(np.rint(times * sr / HOP_LENGTH).astype(int), 0, env.size - 1)
    return env[frames]


def _meas(y, onset_norm, y_gate, onset_gate):
    """``(signal, onset envelope)`` candidates are measured on: the gate source when given."""
    return (y, onset_norm) if y_gate is None else (y_gate, onset_gate)


def _make_candidates(times, y, onset_norm, sr, bass_norm, **fields) -> list[_Candidate]:
    times = np.asarray(times, dtype=float)
    onset = _frame_values(onset_norm, times, sr)
    bass = _frame_values(bass_norm, times, sr)
    levels = _peak_levels_db(y, sr, times)
    return [
        _Candidate(time=float(t), onset=float(o), level_db=float(lv), bass=float(b), **fields)
        for t, o, lv, b in zip(times, onset, levels, bass)
    ]


def _gate(
    cands: list[_Candidate],
    min_energy: float,
    min_bass: float,
    min_level_db: float | None,
    snare: tuple[float, float, float] | None = None,
) -> None:
    """Mark candidates below ``min_energy`` (onset), ``min_bass`` (bass) or ``min_level_db`` (dBFS).

    Hard (drop-start) cuts are exempt from ``min_energy`` and ``min_bass`` but
    must still pass ``min_level_db``. With ``snare = (min_db, bass_min,
    bass_max)``, a soft candidate failing the bass/level (kick) rule is still
    kept, tagged ``"snare"``, when its level is ``>= min_db`` and its bass lies
    in ``[bass_min, bass_max]``; ``min_energy`` still applies to it.
    """
    for c in cands:
        if c.reason:
            continue
        if not c.hard and c.energy_gated and c.onset < min_energy:
            c.reason = "low energy"
        elif not c.hard and c.bass < min_bass:
            c.reason = "low bass"
        elif min_level_db is not None and c.level_db < min_level_db:
            c.reason = "quiet"
        if c.reason in ("low bass", "quiet") and snare is not None and not c.hard:
            snare_db, bass_lo, bass_hi = snare
            if c.level_db >= snare_db and bass_lo <= c.bass <= bass_hi:
                c.reason, c.tag = None, "snare"


def _suppress_weaker_peaks(
    times: np.ndarray,
    strengths: np.ndarray,
    min_interval: float,
    kicks: np.ndarray | None = None,
    double_hit_interval: float | None = None,
) -> np.ndarray:
    """Non-maximum suppression: keep the loudest peak within any ``min_interval`` window.

    Peaks are visited from strongest to weakest; a peak is kept only if no
    already-kept (hence louder) peak lies closer than ``min_interval``. Ties
    favour the earlier peak. Exception (double hit): a kick (``kicks[i]``)
    is also kept when exactly one kept peak lies closer than
    ``min_interval``, that peak is a kick not already in a double hit, and
    the two are at least ``double_hit_interval`` apart. Returns the kept
    timestamps in ascending order.
    """
    order = np.lexsort((times, -strengths))
    kept: list[float] = []
    kept_kick: list[bool] = []
    paired: list[bool] = []
    for i in order:
        t = float(times[i])
        close = [j for j, k in enumerate(kept) if abs(t - k) < min_interval]
        if close:
            if double_hit_interval is None or kicks is None or not kicks[i] or len(close) != 1:
                continue
            j = close[0]
            if not kept_kick[j] or paired[j] or abs(t - kept[j]) < double_hit_interval:
                continue
            paired[j] = True
        kept.append(t)
        kept_kick.append(bool(kicks[i]) if kicks is not None else False)
        paired.append(bool(close))
    return np.asarray(sorted(kept), dtype=float)


def _space_cuts(cands: list[_Candidate], duration: float, beat_offset: float) -> list[float]:
    """Shift surviving candidates by ``beat_offset`` and enforce each one's ``gap``.

    Candidates are visited in time order; one is kept when it lies in
    ``(0, duration)``, at least ``gap`` after the previous kept cut and at
    least ``gap`` before ``duration``. A hard cut first evicts soft cuts closer
    than its gap. Returns ``cut_points`` wrapped with ``0.0`` and ``duration``.
    """
    for c in cands:
        c.cut_time = c.time + beat_offset
    kept: list[_Candidate] = []
    last = 0.0
    for c in sorted((c for c in cands if c.reason is None), key=lambda c: c.cut_time):
        t = c.cut_time
        if not 0.0 < t < duration:
            c.reason = "out of range"
            continue
        if duration - t < c.gap:
            c.reason = "too close"
            continue
        if c.hard:
            while kept and not kept[-1].hard and t - kept[-1].cut_time < c.gap:
                kept.pop().reason = "too close"
            last = kept[-1].cut_time if kept else 0.0
        if t - last >= c.gap and t > last:
            kept.append(c)
            last = t
        else:
            c.reason = "too close"
    return [0.0] + [round(c.cut_time, 6) for c in kept] + [round(duration, 6)]


def _add_timed_snares(
    cands: list[_Candidate],
    cut_points: list[float],
    duration: float,
    after_min: float,
    after_max: float,
    min_db: float,
) -> list[float]:
    """Keep one snare per kept kick: a dropped candidate ``after_min``-``after_max`` s after it.

    Kept kicks are candidates kept by the kick rule (untagged or ``double hit``).
    Eligible candidates were dropped as ``low bass``, ``quiet``, ``weaker
    neighbor`` or ``too close`` (so ``min_energy`` still applies; bass is
    ignored) and have level ``>= min_db``. Per kick the strongest onset wins
    (ties: earliest); each candidate serves one kick. Snares bypass
    ``min_interval`` and do not reset the spacing of later kicks. Returns
    ``cut_points`` with the snare cut times merged in.
    """
    kicks = sorted((c for c in cands if c.reason is None and c.tag in (None, "double hit")),
                   key=lambda c: c.time)
    taken = set(cut_points)
    pool = [c for c in cands
            if c.reason in ("low bass", "quiet", "weaker neighbor", "too close")
            and not c.hard and c.level_db >= min_db and 0.0 < c.cut_time < duration
            and round(c.cut_time, 6) not in taken]
    added = []
    for k in kicks:
        window = [c for c in pool if after_min <= c.time - k.time <= after_max]
        if not window:
            continue
        best = min(window, key=lambda c: (-c.onset, c.time))
        pool.remove(best)
        best.reason, best.tag = None, SNARE_AFTER_TAG
        added.append(round(best.cut_time, 6))
    if not added:
        return cut_points
    return [0.0] + sorted(set(cut_points[1:-1]) | set(added)) + [cut_points[-1]]


SNAP_HOP = 128  # ~2.9 ms at 44.1 kHz: onset resolution for --snap-to-onset


def _onset_peaks(y: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """Drum hits for snapping: ``(times, strengths)`` of peak-picked percussive onsets.

    Onset strength of the percussive component at ``SNAP_HOP`` resolution,
    normalized to its peak; peaks come from ``librosa.onset.onset_detect``
    (default peak picking), so flat or silent stretches have no onsets.
    """
    if y.size == 0 or not np.any(y):
        return np.zeros(0), np.zeros(0)
    env = librosa.onset.onset_strength(y=librosa.effects.percussive(y), sr=sr, hop_length=SNAP_HOP)
    env = _global_normalize(env)
    frames = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=SNAP_HOP, units="frames")
    frames = np.asarray(frames, dtype=int)
    return librosa.frames_to_time(frames, sr=sr, hop_length=SNAP_HOP), env[frames]


def _snap_cuts(
    cands: list[_Candidate],
    duration: float,
    beat_offset: float,
    onset_times: np.ndarray,
    onset_strengths: np.ndarray,
    window: float,
) -> list[float]:
    """Move each kept cut's grid time to the strongest onset within ``+/-window`` s.

    Runs after gating/spacing: kept candidates (``reason is None``) are
    visited in time order; the strongest onset within the window of the
    candidate's detection time (before ``beat_offset``) becomes its new time,
    and ``beat_offset`` is added after snapping. A cut stays where it is when
    the window has no onset, or when the snapped cut would not lie strictly
    after the previous (final) cut and strictly before the next cut and inside
    ``(0, duration)``; this also keeps the second of two cuts competing for one
    onset at its grid time. Cuts are never added, removed or reordered.
    Returns the new ``cut_points``.
    """
    kept = sorted((c for c in cands if c.reason is None), key=lambda c: c.cut_time)
    prev = 0.0
    for i, c in enumerate(kept):
        nxt = kept[i + 1].cut_time if i + 1 < len(kept) else duration
        w = (onset_times >= c.time - window - 1e-9) & (onset_times <= c.time + window + 1e-9)
        if np.any(w):
            hit = float(onset_times[w][np.argmax(onset_strengths[w])])
            new = hit + beat_offset
            if prev < new < nxt and 0.0 < new < duration:
                c.snap_ms = (new - c.cut_time) * 1000.0
                c.cut_time = new
        prev = c.cut_time
    return [0.0] + [round(c.cut_time, 6) for c in kept] + [round(duration, 6)]


GATES = ("absolute", "relative")
# --gate relative percentiles, tuned on presets/why20sec_perfect.yaml (ADAPTIVE_REPORT.md):
# that edit keeps every beat and only the strong 8th notes, so beats get no percentile cut.
DEFAULT_GATE_PERCENTILE = 45.0  # inserted --subdivide points
DEFAULT_GATE_MAIN_PERCENTILE = 0.0  # main points (beats)
STRENGTH_FLOOR_DB = -30.0  # --gate relative: levels map linearly from this (0) to 0 dBFS (1)
STRENGTH_ONSET_WEIGHT = 0.25  # the rest is the level, which separates real hits better
GATE_MEDIAN_FLOOR = 0.5  # --gate relative: a point also needs this fraction of its group's median
DENSITIES = ("half", "beats", "sub")


def drum_strength(onset: float, level_db: float) -> float:
    """``--gate relative`` strength in ``[0, 1]``: weighted onset plus level.

    ``STRENGTH_ONSET_WEIGHT`` x the normalized onset plus the rest x the level
    mapped linearly from ``STRENGTH_FLOOR_DB`` (0) to 0 dBFS (1), so a loud,
    sharp hit scores near 1 and a quiet, smeared point near 0.
    """
    level = min(max((level_db - STRENGTH_FLOOR_DB) / -STRENGTH_FLOOR_DB, 0.0), 1.0)
    return STRENGTH_ONSET_WEIGHT * float(onset) + (1.0 - STRENGTH_ONSET_WEIGHT) * level


def _relative_gate(cands: list[_Candidate], percentile: float,
                   main_percentile: float = DEFAULT_GATE_MAIN_PERCENTILE) -> dict:
    """Drop candidates weaker than a percentile of their own group's strengths.

    Groups are main points (``sub == 0``, ``main_percentile``) and inserted
    ``--subdivide`` points (``sub > 0``, ``percentile``), each with its own
    threshold, so a sub point must be strong for a sub point. The threshold
    is never below ``GATE_MEDIAN_FLOOR`` x the group's median strength, so
    even at percentile 0 a beat with (almost) no drum on it is dropped.
    Only candidates still alive are measured and gated; hard (drop-start)
    cuts are exempt. A candidate is kept when its strength is ``>=`` the
    threshold. Returns ``{group: {"percentile", "threshold", "count",
    "kept"}}`` for the groups that have candidates.
    """
    out: dict = {}
    for c in cands:
        c.strength = drum_strength(c.onset, c.level_db)
    for group, member, pct in (("main", lambda c: c.sub == 0, main_percentile),
                               ("sub", lambda c: c.sub > 0, percentile)):
        pool = [c for c in cands if c.reason is None and not c.hard and member(c)]
        if not pool:
            continue
        strengths = [c.strength for c in pool]
        thr = max(float(np.percentile(strengths, pct)), GATE_MEDIAN_FLOOR * float(np.median(strengths)))
        for c in pool:
            if c.strength < thr - 1e-12:
                c.reason = "weak"
        out[group] = {"percentile": pct, "threshold": round(thr, 4), "count": len(pool),
                      "kept": sum(c.reason is None for c in pool)}
    return out


def _apply_density(cands: list[_Candidate], sections: list[dict], downbeats: np.ndarray) -> None:
    """``--density auto``: drop grid points a section's density does not use (reason ``density``).

    ``sections`` are ``{"start", "end", "density"}`` with density ``sub``
    (beats and inserted points), ``beats`` (beats only) or ``half`` (every
    2nd beat, phased so downbeats stay). A point belongs to the section
    containing its detection time (the last section also owns its end);
    points outside every section keep all points.
    """
    if not sections:
        return
    mains = sorted((c for c in cands if c.sub == 0), key=lambda c: c.time)
    phase = 0
    if downbeats.size:
        for i, c in enumerate(mains):
            if np.min(np.abs(downbeats - c.time)) <= DOWNBEAT_TOLERANCE:
                phase = i % 2
                break
    index = {id(c): i for i, c in enumerate(mains)}
    last = sections[-1]
    for c in cands:
        if c.reason:
            continue
        sec = next((s for s in sections if s["start"] <= c.time < s["end"]), None)
        if sec is None and c.time == last["end"]:
            sec = last
        density = sec["density"] if sec else "sub"
        if c.sub > 0 and density != "sub":
            c.reason = "density"
        elif c.sub == 0 and density == "half" and index[id(c)] % 2 != phase:
            c.reason = "density"


def _lead_cuts(cands: list[_Candidate], duration: float, lead_frames: int, fps: float) -> list[float]:
    """Move every kept cut ``lead_frames`` frames earlier (``--lead-frames``), at ``fps``.

    Works on whole frames of the renderer's quantization (``round(t * fps)``):
    a cut on frame ``f`` moves to ``f - lead_frames``, but never to frame 0
    (the start) or onto/before the previous cut's final frame, so cuts never
    cross or merge; the lead actually applied is stored per candidate.
    Returns the new ``cut_points``.
    """
    kept = sorted((c for c in cands if c.reason is None), key=lambda c: c.cut_time)
    prev = 0
    for c in kept:
        f = round(c.cut_time * fps)
        new = min(f, max(f - lead_frames, prev + 1))
        c.lead = f - new
        if c.lead:
            c.cut_time -= c.lead / fps
        prev = max(prev, new)
    return [0.0] + [round(c.cut_time, 6) for c in kept] + [round(duration, 6)]


DEFAULT_HIT_WINDOW_MS = 40.0
MATCHED_LEVEL_DROP_DB = 3.0  # --match-snares: a matched hit may be this much quieter than the snares it matched


def _revive_matched(cands: list[_Candidate], hits: dict, hit_levels: np.ndarray, level_gate: float,
                    window: float) -> None:
    """``--match-snares``: a matched snare slightly below the level gate still counts.

    ``hits["matched"]`` maps a relabelled hit to the confirmed snares it
    matched. A candidate dropped as ``quiet`` comes back when the onset
    nearest to it (within ``window``) is such a hit and its level is within
    ``MATCHED_LEVEL_DROP_DB`` of those snares' median level, or of the gate
    when they are below it, so the limit is never more than that under the
    gate. No other quiet candidate is touched.
    """
    times = np.asarray(hits["times"], float)
    for c in cands:
        if c.reason != "quiet":
            continue
        i = int(np.argmin(np.abs(times - c.time)))
        if i in hits["matched"] and abs(times[i] - c.time) <= window + 1e-9:
            ref = max(float(np.median(hit_levels[hits["matched"][i]])), level_gate)
            if c.level_db >= ref - MATCHED_LEVEL_DROP_DB:
                c.reason = None


def _add_808_attacks(cands: list[_Candidate], new: list[_Candidate], attacks: list[dict], hits: dict,
                     taken: np.ndarray, level_gate: float) -> dict:
    """``--cut-808``: struck 808s of the bass stem become candidates with a kick hit of their own.

    ``new`` holds one candidate per ``attacks`` entry; the ones added go to
    ``cands`` with the attack's level; one under ``level_gate`` is left out. An
    attack just after or together with one of the loud drum hits ``taken``
    (from ``AFTER_KICK_SECONDS`` before it to ``MERGE_SECONDS`` after it) is
    the low end of that hit, which has its cut already. Returns the hits with
    the new kicks (``k808``); each attack's ``decision`` is completed in place.
    """
    from src.drum_hits import AFTER_KICK_SECONDS, MERGE_SECONDS

    added = []
    for c, a in zip(new, attacks):
        if a["decision"] != "808":
            continue
        if np.any((taken >= c.time - AFTER_KICK_SECONDS - 1e-9) & (taken <= c.time + MERGE_SECONDS + 1e-9)):
            a["decision"] = "808 under a drum hit"
            continue
        c.level_db = a["level_db"]
        if c.level_db < level_gate:
            a["decision"] = "808, too quiet"  # not a hit either: a loud hat nearby must not take its kick
            continue
        cands.append(c)
        added.append(c.time)
    if not added:
        return hits
    cands.sort(key=lambda c: c.time)
    n, m = len(hits["times"]), len(added)
    times = np.concatenate([np.asarray(hits["times"], float), added])
    order = np.argsort(times, kind="stable")
    out = {**hits, "times": times[order], "types": [([*hits["types"], *([{"kick"}] * m)])[i] for i in order],
           "strengths": np.concatenate([np.asarray(hits["strengths"], float), np.ones(m)])[order],
           "type_strength": {k: np.concatenate([np.asarray(v, float), np.full(m, 0.0 if k == "kick" else -120.0)])[order]
                             for k, v in hits["type_strength"].items()},
           "k808": np.concatenate([np.asarray(hits.get("k808", np.zeros(n)), bool), np.ones(m, bool)])[order],
           "added_808": int(hits.get("added_808", 0)) + m}
    if hits.get("matched"):  # follow the hits to their new positions
        at = {int(old): k for k, old in enumerate(order)}
        out["matched"] = {at[i]: [at[j] for j in js] for i, js in hits["matched"].items()}
    return out


def _hit_rank(c: _Candidate) -> int:
    """--hits priority: downbeats (and drop-start hard cuts) 0, other beats 1, inserted sub points 2."""
    return 0 if (c.downbeat or c.hard) else (1 if c.sub == 0 else 2)


def _assign_hits(cands: list[_Candidate], hits: dict, hit_types: list[str], strong: np.ndarray,
                 window: float) -> None:
    """``--hits``: give every live candidate its own chosen-type drum hit, or drop it.

    A hit is *eligible* for a candidate when it lies within ``+/-window`` of
    the candidate's detection time and carries a chosen type. On inserted sub
    points it must also pass its type's strength percentile (``strong``);
    beats and downbeats take any chosen-type hit, so the percentile only
    thins out ghost notes between beats.

    Candidates claim hits in priority order (``_hit_rank``: downbeats, then
    beats, then sub points; ties: closest to its hit, then earlier), each
    taking its strongest unclaimed eligible hit, so a hit two grid points
    compete for goes to the downbeat/beat, else the closer point, and each hit
    yields at most one cut. A live candidate left without a hit is dropped:
    ``hit taken`` (its eligible hits went to higher-priority points),
    ``weak hit`` (only hits below the percentile) or ``no hit``.

    ``c.hit`` is the debug label from the same decision: a chosen type in
    upper case counts for this candidate, lower case means it is there but
    below the percentile; other types are shown as found. A kick from the
    bass stem (``hits["k808"]``) reads ``K808``, a snare from
    ``--match-snares`` (``hits["matched"]``) ``S*``.
    """
    from src.drum_hits import LETTER, TYPES

    times = np.asarray(hits["times"], float)
    strengths = np.asarray(hits["strengths"], float)
    typed = np.array([any(k in s for k in hit_types) for s in hits["types"]], dtype=bool)
    k808 = hits.get("k808")
    matched = hits.get("matched", {})
    eligible: dict[int, list[int]] = {}
    for c in cands:
        near = np.flatnonzero(np.abs(times - c.time) <= window + 1e-9)
        sub_point = _hit_rank(c) == 2
        ok = [int(i) for i in near if typed[i] and (strong[i] or not sub_point)]
        eligible[id(c)] = ok
        letters = []
        for k in TYPES:
            on = [i for i in near if k in hits["types"][i]]
            if not on:
                continue
            counted = k not in hit_types or any(i in ok for i in on)
            letter = LETTER[k] + ("808" if k == "kick" and k808 is not None and any(k808[i] for i in on) else "")
            if k == "snare" and any(i in matched for i in on):
                letter += "*"
            letters.append(letter if counted else letter.lower())
        c.hit = "+".join(letters)
        c.hit_index = None

    def best(c):
        return max(eligible[id(c)], key=lambda i: (strengths[i], -abs(times[i] - c.time)))

    live = [c for c in cands if c.reason is None and eligible[id(c)]]
    claimed: set[int] = set()
    for c in sorted(live, key=lambda c: (_hit_rank(c), abs(times[best(c)] - c.time), c.time)):
        free = [i for i in eligible[id(c)] if i not in claimed]
        if free:
            i = max(free, key=lambda i: (strengths[i], -abs(times[i] - c.time)))
            claimed.add(i)
            c.hit_index = i
            c.hit_kind = next(k for k in hit_types if k in hits["types"][i])
    _assign_roll_hits(cands, hits, hit_types, typed & strong, eligible, claimed)
    for c in cands:
        if c.reason is None and c.hit_index is None:
            if eligible[id(c)]:
                c.reason = "hit taken"
            elif any(ch.islower() for ch in c.hit):
                c.reason = "weak hit"
            else:
                c.reason = "no hit"


def _keep_steady_hits(cands: list[_Candidate], hits: dict, duration: float, level_gate: float,
                      window: float) -> list[list[float]]:
    """``--steady-hits``: keep the candidates of ``src.drum_hits.steady_hits``; returns the hit times per series.

    Runs after ``_assign_hits``. Each one takes the strongest free drum onset
    within ``window`` without a kick/snare label; without one it is no hit and
    the whole series is left alone.
    """
    from src.drum_hits import steady_hits

    order = sorted(cands, key=lambda c: c.time)
    times, strengths = np.asarray(hits["times"], float), np.asarray(hits["strengths"], float)
    claimed = {c.hit_index for c in cands if c.reason is None}
    out = []
    for series in steady_hits([c.time for c in order], [c.level_db for c in order],
                              [c.reason is not None and not set((c.hit or "").upper()) & {"K", "S"} for c in order],
                              [c.time for c in order if c.reason is None], duration, level_gate):
        picked = {}
        for k in series:
            near = [int(i) for i in np.flatnonzero(np.abs(times - order[k].time) <= window + 1e-9)
                    if i not in claimed and not hits["types"][i] & {"kick", "snare"}]
            if not near:
                break
            picked[k] = max(near, key=lambda i: (strengths[i], -abs(times[i] - order[k].time)))
            claimed.add(picked[k])
        if len(picked) < len(series):
            continue
        for k, i in picked.items():
            c = order[k]
            c.reason, c.tag, c.hit_index = None, "steady", i
            c.hit_kind = "hat" if "hat" in hits["types"][i] else None
        out.append([round(float(times[i]), 6) for i in picked.values()])
    return out


def _keep_main_beats(cands: list[_Candidate], beats, hits: dict, duration: float, level_gate: float,
                     window: float) -> dict:
    """``--main-beats``: of the kept cuts only those on a tracked beat, and whole rolls, stay.

    Dropped cuts get the reason ``off beat``, roll hits the tag ``roll``. Then
    each beat still without a cut takes its loudest ``quiet`` hit labelled
    snare only that reaches the song's own snare limit
    (``src.main_beats.snare_limit``; tag ``quiet snare``). When the grid
    doesn't fit the song (``src.main_beats.fit_grid``) nothing changes.
    Returns the fit plus the cut counts.
    """
    from src import main_beats as mb

    times = np.asarray(hits["times"], float)
    kept = sorted((c for c in cands if c.reason is None), key=lambda c: times[c.hit_index])
    fit = mb.fit_grid(beats, [times[c.hit_index] for c in kept if set((c.hit or "").upper()) & {"K", "S"}])
    fit.update(before=len(kept), cuts=len(kept), rolls=0, quiet_snares=0, snare_limit=None)
    if fit["misfit"]:
        return fit
    grid = np.sort(np.asarray(beats, float)) + fit["offset"]
    keep, roll, used = mb.pick([times[c.hit_index] for c in kept], [c.level_db for c in kept], grid)
    for c, stays, rolls in zip(kept, keep, roll):
        if not stays:
            c.reason = "off beat"
        elif rolls:
            c.tag = "roll"
    fit.update(cuts=int(keep.sum()), rolls=int(roll.sum()))

    snares = [c for c in cands if c.hit in ("S", "S*")]
    if not snares:
        return fit
    limit = fit["snare_limit"] = min(level_gate, mb.snare_limit([c.level_db for c in snares]))
    cuts = [c.cut_time for c in kept if c.reason is None]
    for c in sorted((c for c in snares if c.reason == "quiet" and c.level_db >= limit), key=lambda c: -c.level_db):
        near = [int(i) for i in np.flatnonzero(np.abs(times - c.time) <= window + 1e-9) if "snare" in hits["types"][i]]
        hit = min(near, key=lambda i: abs(times[i] - c.time))
        (beat,), (on,) = mb.nearest_beat([times[hit]], grid)
        if not on or int(beat) in used or not 0.0 < c.cut_time < duration \
                or any(abs(c.cut_time - t) < c.gap for t in cuts):
            continue
        used.add(int(beat))
        cuts.append(c.cut_time)
        c.reason, c.tag, c.hit_index, c.hit_kind = None, "quiet snare", hit, "snare"
        fit["quiet_snares"] += 1
    return fit


ROLL_MIN_HITS = 3  # a roll: at least this many consecutive chosen-type hits ...
ROLL_REGULARITY = 1.3  # ... whose gaps differ by at most this factor (longest / shortest) ...
ROLL_GRID_FRACTION = 0.9  # ... and are shorter than this fraction of the grid step at the point


def _roll_runs(times: np.ndarray, usable: np.ndarray) -> np.ndarray:
    """Per hit, the gap of the regular run of ``usable`` hits it belongs to (``inf`` when none).

    A run is ``ROLL_MIN_HITS`` or more consecutive usable hits (in time
    order, other onsets ignored) whose gaps stay within ``ROLL_REGULARITY``
    of each other; the value is the run's median gap.
    """
    idx = np.flatnonzero(usable)
    out = np.full(times.size, np.inf)
    if idx.size < ROLL_MIN_HITS:
        return out
    gaps = np.diff(times[idx])
    start = 0
    while start < gaps.size:
        end = start + 1  # gaps[start:end] is the run's gaps
        while end < gaps.size and max(gaps[start:end + 1]) <= ROLL_REGULARITY * min(gaps[start:end + 1]):
            end += 1
        if end - start + 1 >= ROLL_MIN_HITS:
            g = float(np.median(gaps[start:end]))
            out[idx[start:end + 1]] = np.minimum(out[idx[start:end + 1]], g)
            start = end
        else:
            start += 1
    return out


def _assign_roll_hits(cands: list[_Candidate], hits: dict, hit_types: list[str], usable: np.ndarray,
                      eligible: dict[int, list[int]], claimed: set[int]) -> None:
    """``--hits``: grid points with no hit at all take a free hit of a roll faster than the grid.

    A fast roll (e.g. triplet snares against a 16th grid) puts its hits
    between grid points, outside every point's hit window, so the roll had
    no cuts ("no hit"). Only a live candidate with *no* eligible hit is
    considered: it takes the closest unclaimed ``usable`` hit that lies
    closer to it than to its neighbouring grid points and belongs to a
    regular run (``_roll_runs``) whose gap is shorter than
    ``ROLL_GRID_FRACTION`` x the grid step there. Its debug label gets a
    ``~`` (``S~``). Candidates take roll hits in ``_hit_rank`` order, then
    time.
    """
    from src.drum_hits import label

    times = np.asarray(hits["times"], float)
    roll_gap = _roll_runs(times, usable)
    if not np.isfinite(roll_gap).any():
        return
    grid = sorted(cands, key=lambda c: c.time)
    pos = {id(c): k for k, c in enumerate(grid)}
    waiting = [c for c in cands if c.reason is None and c.hit_index is None and not eligible[id(c)]]
    for c in sorted(waiting, key=lambda c: (_hit_rank(c), c.time)):
        k = pos[id(c)]
        prev = grid[k - 1].time if k > 0 else -np.inf
        nxt = grid[k + 1].time if k + 1 < len(grid) else np.inf
        step = min(c.time - prev, nxt - c.time)
        best = None
        for i in np.flatnonzero(np.isfinite(roll_gap)):
            t = times[i]
            if i in claimed or not (prev < t < nxt) or roll_gap[i] >= ROLL_GRID_FRACTION * step:
                continue
            d = abs(t - c.time)
            if d < t - prev and d < nxt - t and (best is None or d < abs(times[best] - c.time)):
                best = int(i)
        if best is not None:
            claimed.add(best)
            c.hit_index = best
            c.hit_kind = next(k for k in hit_types if k in hits["types"][best])
            c.hit = label(hits["types"][best]) + "~"


def _space_hit_cuts(cands: list[_Candidate], duration: float, beat_offset: float, strengths: np.ndarray) -> None:
    """``--hits`` spacing: of cuts closer than their gap, the stronger hit survives (not the earlier one).

    Kept candidates are visited by priority: downbeats/hard cuts first, then
    by the strength of their assigned hit, then earlier; one is kept when no
    already-kept cut lies closer than its gap. The gap to the song's start and
    end also applies, except to downbeats (a downbeat with a hit is never
    dropped for spacing). Cuts outside ``(0, duration)`` are dropped as
    ``out of range``.
    """
    for c in cands:
        c.cut_time = c.time + beat_offset
    live = [c for c in cands if c.reason is None]
    order = sorted(live, key=lambda c: (_hit_rank(c) != 0, -float(strengths[c.hit_index]), c.time))
    kept: list[float] = []
    for c in order:
        t = c.cut_time
        if not 0.0 < t < duration:
            c.reason = "out of range"
        elif _hit_rank(c) != 0 and (t < c.gap or duration - t < c.gap):
            c.reason = "too close"
        elif any(abs(t - k) < c.gap for k in kept):
            c.reason = "too close"
        else:
            kept.append(t)


def _snap_to_assigned(cands: list[_Candidate], duration: float, beat_offset: float, times: np.ndarray) -> list[float]:
    """Move each kept cut to its assigned hit (plus ``beat_offset``), never past a neighbouring cut."""
    kept = sorted((c for c in cands if c.reason is None), key=lambda c: c.cut_time)
    prev = 0.0
    for i, c in enumerate(kept):
        nxt = kept[i + 1].cut_time if i + 1 < len(kept) else duration
        new = float(times[c.hit_index]) + beat_offset
        if prev < new < nxt and 0.0 < new < duration:
            c.snap_ms = (new - c.cut_time) * 1000.0
            c.cut_time = new
        prev = c.cut_time
    return [0.0] + [round(c.cut_time, 6) for c in kept] + [round(duration, 6)]


def _subdivide(times: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Insert ``n - 1`` evenly spaced points between each pair of consecutive times.

    Returns ``(grid, sub)``: the sorted grid and, per point, ``0`` for an
    original time or ``k`` (``1..n-1``) for the k-th inserted point after it.
    With ``n == 1`` or fewer than two times the input is returned unchanged.
    """
    times = np.asarray(times, dtype=float)
    if n <= 1 or times.size < 2:
        return times, np.zeros(times.size, dtype=int)
    frac = np.arange(n) / n
    starts, spans = times[:-1], np.diff(times)
    grid = np.concatenate([(starts[:, None] + spans[:, None] * frac[None, :]).ravel(), times[-1:]])
    sub = np.concatenate([np.tile(np.arange(n), starts.size), [0]])
    return grid, sub


def _debug_rows(cands: list[_Candidate], cut_points: list[float], subdivide: int = 1,
                snap: bool = False, strength: bool = False, lead: bool = False,
                hit: bool = False) -> list[dict]:
    """One row per candidate: time, gap to previous cut, level, onset, bass, kept/reason.

    With ``subdivide > 1`` each row also has ``sub`` (0 = tracked beat, k =
    k-th inserted point after it). With ``snap`` rows also have ``snap_ms``
    (the --snap-to-onset shift of a kept cut, ``None`` for dropped rows). With
    ``strength`` rows have ``strength`` (--gate relative) and with ``lead``
    ``lead`` (--lead-frames applied, ``None`` for dropped rows)."""
    rows = []
    for c in sorted(cands, key=lambda c: (c.cut_time, c.time)):
        t = round(c.cut_time, 6)
        prev = max((p for p in cut_points[:-1] if p < t), default=0.0)
        rows.append({
            "time": t,
            "gap": round(t - prev, 6),
            "level_db": round(c.level_db, 2),
            "onset": round(c.onset, 4),
            "bass": round(c.bass, 4),
            "kept": c.reason is None,
            "reason": c.reason or c.tag or "",
            "downbeat": c.downbeat,
        })
        if subdivide > 1:
            rows[-1]["sub"] = c.sub
        if snap:
            rows[-1]["snap_ms"] = round(c.snap_ms, 1) if c.reason is None else None
        if strength:
            rows[-1]["strength"] = None if c.strength is None else round(c.strength, 4)
        if lead:
            rows[-1]["lead"] = c.lead if c.reason is None else None
        if hit:
            rows[-1]["hit"] = c.hit or ""
    return rows


def _detect_spikes(onset_norm: np.ndarray, sr: int) -> tuple[float, np.ndarray]:
    """Return ``(bpm, peak_times)``: peak-picked frames of the normalized onset envelope."""
    tempo = librosa.feature.tempo(onset_envelope=onset_norm, sr=sr, hop_length=HOP_LENGTH)
    bpm = float(np.atleast_1d(tempo)[0])
    peaks = librosa.onset.onset_detect(
        onset_envelope=onset_norm,
        sr=sr,
        hop_length=HOP_LENGTH,
        units="frames",
        backtrack=False,
        normalize=False,
        **SPIKE_PEAK_PICK,
    )
    peaks = np.asarray(peaks, dtype=int)
    return bpm, librosa.frames_to_time(peaks, sr=sr, hop_length=HOP_LENGTH)


def _detect_drop_sections(curve: np.ndarray, sr: int, duration: float) -> list[tuple[float, float]]:
    """Return ``[(drop_start, drop_end), ...]`` from a smoothed bass loudness curve.

    The curve is normalized to its peak. A drop is a passage that rises to at
    least ``DROP_HIGH_THRESHOLD``, holds there for ``DROP_MIN_SECONDS``, and
    sits at least ``DROP_MIN_JUMP`` above the quietest point of the preceding
    ``DROP_LOOKBACK_SECONDS`` (the build-up). Passages already loud at the very
    start of the track have no build-up and are not drops. Boundaries are the
    points where the curve crosses halfway between build-up and plateau level,
    which for a centered moving average is where the underlying step occurs.
    Tracks without such a jump (including silence) yield ``[]``.
    """
    if curve.size == 0 or float(curve.max()) <= 1e-8:
        return []
    c = curve / float(curve.max())
    times = librosa.frames_to_time(np.arange(c.size), sr=sr, hop_length=HOP_LENGTH)
    lookback = max(1, int(round(DROP_LOOKBACK_SECONDS * sr / HOP_LENGTH)))

    edges = np.diff(np.concatenate([[0], (c >= DROP_HIGH_THRESHOLD).astype(int), [0]]))
    run_starts, run_ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)

    drops: list[tuple[float, float]] = []
    for s, e in zip(run_starts, run_ends):
        if s == 0 or (drops and times[s] < drops[-1][1]):
            continue
        pre_level = float(c[max(0, s - lookback):s].min())
        plateau = float(np.median(c[s:e]))
        if plateau - pre_level < DROP_MIN_JUMP:
            continue
        mid = 0.5 * (pre_level + plateau)
        i = s
        while i > 0 and c[i - 1] >= mid:
            i -= 1
        j = e
        while j < c.size and c[j] >= mid:
            j += 1
        start = float(times[i])
        end = float(times[j]) if j < c.size else duration
        end = min(end, duration)
        if end - start >= DROP_MIN_SECONDS:
            drops.append((start, end))
    return drops


def _snap_drop_start(
    start: float, end: float, beat_times: np.ndarray, period: float, bass_raw: np.ndarray, sr: int
) -> float:
    """Snap a coarse drop start to the first beat whose bass hit is drop-loud.

    The smoothed curve locates the jump only to within about a beat, because
    impulsive kicks make it rise in steps. Beats within 1.5 periods of the
    coarse start are checked against the raw bass band: the first whose local
    peak reaches halfway between the build-up and in-drop beat peaks wins.
    Falls back to the nearest beat within one period, else the coarse start.
    """
    if beat_times.size == 0:
        return start
    nearest = float(beat_times[int(np.argmin(np.abs(beat_times - start)))])
    fallback = nearest if abs(nearest - start) <= max(period, 1e-9) else start
    if period <= 0 or bass_raw.size == 0:
        return fallback

    def peak(b: float) -> float:
        lo, hi = librosa.time_to_frames([b - 0.05, b + 0.1], sr=sr, hop_length=HOP_LENGTH)
        lo, hi = max(int(lo), 0), min(int(hi) + 1, bass_raw.size)
        return float(bass_raw[lo:hi].max()) if hi > lo else 0.0

    window = 1.5 * period
    before = beat_times[(beat_times >= start - DROP_LOOKBACK_SECONDS) & (beat_times < start - window)]
    inside = beat_times[(beat_times > start + window) & (beat_times < end)]
    if before.size == 0 or inside.size == 0:
        return fallback
    threshold = 0.5 * (np.median([peak(b) for b in before]) + np.median([peak(b) for b in inside]))
    for b in beat_times[(beat_times >= start - window) & (beat_times <= start + window)]:
        if peak(float(b)) >= threshold:
            return float(b)
    return fallback


def _drop_cut_times(
    beat_times: np.ndarray,
    drops: list[tuple[float, float]],
    bass_raw: np.ndarray,
    sr: int,
    every_beat: bool = False,
) -> tuple[list[tuple[float, str]], list[tuple[float, float]]]:
    """Section-adaptive cut times as ``(time, kind)`` with kind ``hard``/``inside``/``outside``.

    Each drop start is snapped to its first loud bass beat (see
    ``_snap_drop_start``) and becomes a hard cut. Inside drops every beat and
    half-beat is a candidate; outside drops every ``DROP_SLOW_BEAT_STEP``-th
    beat of each section is (every beat when ``every_beat``, so the
    loudness/bass gates pick the cuts instead of the calm step). Returns the times and the snapped drop intervals.
    """
    period = float(np.median(np.diff(beat_times))) if beat_times.size > 1 else 0.0
    snapped = [(start, end) for start, end in
               ((_snap_drop_start(s, e, beat_times, period, bass_raw, sr), e) for s, e in drops) if start < end]

    def in_drop(t: float) -> bool:
        return any(s <= t < e for s, e in snapped)

    out: list[tuple[float, str]] = []
    for s, e in snapped:
        out.append((s, "hard"))
        grid = np.concatenate([[s], beat_times[(beat_times > s) & (beat_times < e)]])
        for k, a in enumerate(grid):
            if a > s:
                out.append((float(a), "inside"))
            # half-beat subdivision (DROP_FAST_BEAT_STEP); the last beat uses the median period
            span = grid[k + 1] - a if k + 1 < grid.size else period
            if 0.0 < span <= 1.5 * period and a + span * DROP_FAST_BEAT_STEP < e:
                out.append((float(a + span * DROP_FAST_BEAT_STEP), "inside"))

    count = 0  # beat index within the current non-drop section
    for t in beat_times:
        if in_drop(float(t)):
            count = 0  # the next non-drop section restarts its 4-beat count
            continue
        if every_beat or count % DROP_SLOW_BEAT_STEP == 0:
            out.append((float(t), "outside"))
        count += 1
    return out, snapped


def analyze_beats(
    audio_path: str,
    beat_step: int = 1,
    min_interval: float | None = None,
    beat_offset: float = 0.0,
    min_energy: float = 0.0,
    start_bpm: float | None = None,
    mode: str = "beats",
    min_level_db: float | None = None,
    debug: bool = False,
    target: str = "full",
    min_bass: float = 0.0,
    snares: bool = False,
    snare_min_db: float = DEFAULT_SNARE_MIN_DB,
    snare_bass_min: float = DEFAULT_SNARE_BASS_MIN,
    snare_bass_max: float = DEFAULT_SNARE_BASS_MAX,
    double_hit_interval: float | None = None,
    snare_after_min: float = DEFAULT_SNARE_AFTER_MIN,
    snare_after_max: float = DEFAULT_SNARE_AFTER_MAX,
    analysis_audio: str | None = None,
    beats: dict | None = None,
    cut_on: str = "beats",
    subdivide: int = 1,
    snap_to_onset: float = 0.0,
    snap_audio: str | None = None,
    gate_audio: str | None = None,
    gate_source: str = "mix",
    gate: str = "absolute",
    gate_percentile: float = DEFAULT_GATE_PERCENTILE,
    gate_main_percentile: float = DEFAULT_GATE_MAIN_PERCENTILE,
    density: list[dict] | None = None,
    lead_frames: int = 0,
    fps: float = 30.0,
    drum_hits: dict | None = None,
    hit_types: list[str] | None = None,
    hit_percentiles: dict | None = None,
    hit_window_ms: float = DEFAULT_HIT_WINDOW_MS,
    attacks_808: list[dict] | None = None,
    steady_hits: bool = False,
    skip_doubles: list[str] | None = None,
    intro_onsets: list[dict] | None = None,
    main_beats: bool = False,
) -> dict:
    """Detect beats in an audio file and derive video cut points.

    Args:
        audio_path: Path to the audio file.
        beat_step: Cut on every Nth detected beat (1 = every beat; ``beats`` mode only).
        min_interval: Minimum segment length in seconds. Any value ``>= 0``
            (including ``0.0``) is applied exactly as given in every mode.
            ``None`` (default) means ``0.0`` in ``beats``/``spikes`` mode and
            the section defaults in ``drops`` mode (``0.25`` s outside drops,
            ``0.12`` s inside).
        beat_offset: Seconds added to every interior cut timestamp (negative
            values cut slightly early, e.g. ``-0.04``). The start (``0.0``) and
            end (``duration``) cut points are never shifted, and shifted cuts
            falling outside ``(0, duration)`` are dropped.
        min_energy: Minimum normalized onset strength in ``[0.0, 1.0]`` (onset
            strength divided by the track's peak). ``0.0`` (default) keeps
            every candidate. Never gates drop detection or drop-start cuts.
        start_bpm: Optional initial tempo estimate for the beat tracker
            (librosa's default of 120 BPM when ``None``). Unused in ``spikes`` mode.
        mode: ``"beats"`` (default) cuts on tempo-grid beats from
            ``beat_track``. ``"spikes"`` cuts on percussive onset peaks
            (off-grid transients included); among peaks closer than
            ``min_interval`` only the strongest onset survives. ``"drops"``
            detects drop sections from a smoothed 20-150 Hz bass curve and
            adapts pacing: every 4 beats outside drops, a hard cut on each
            drop's first beat, then every beat and half-beat inside drops.
        min_level_db: Each candidate's peak level
            is ``20*log10(max |y|)`` within +/-30 ms; candidates quieter than
            this (dBFS) are dropped, drop-start hard cuts included. ``None``
            (default) applies ``-4.0``; passing a value explicitly also makes
            ``drops`` mode consider every beat outside drops. In ``beats``
            mode only an explicit value gates (beats below it are dropped as
            ``quiet``); ``None`` keeps every beat there.
        debug: When true, the result also contains ``debug``: one row per
            candidate with ``time``, ``gap``, ``level_db``, ``onset``,
            ``bass``, ``kept`` and ``reason`` (``quiet``, ``low energy``,
            ``low bass``, ``too close``, ``weaker neighbor`` or ``out of range``).
        target: ``spikes`` only. ``"full"`` (default) takes candidates from
            full-band percussive onsets; ``"bass"`` from onsets of the
            percussive 20-150 Hz STFT bins (no mel), so vocals and hi-hats do
            not create candidates. Ignored in other modes.
        min_bass: ``spikes``/``drops`` only, in ``[0.0, 1.0]``. Candidates
            whose normalized 20-150 Hz level (the debug ``bass`` value) is
            below this are dropped (not drop-start hard cuts). A value above
            ``0`` also makes ``drops`` mode consider every beat outside drops.
        snares: ``spikes`` only. Besides candidates passing the kick rule
            (``min_bass`` and ``min_level_db``), also keep candidates with
            level ``>= snare_min_db`` and bass in
            ``[snare_bass_min, snare_bass_max]``; their debug reason is
            ``"snare"`` (with ``kept`` true). Also, after spacing, keep for
            each kept kick the strongest dropped candidate lying
            ``snare_after_min``-``snare_after_max`` s after it with level
            ``>= snare_min_db`` (bass ignored, ``min_interval`` bypassed);
            debug reason ``"snare after kick"``. Ignored in other modes.
        snare_min_db: Snare peak-level threshold in dBFS (default ``-2.0``).
        snare_bass_min: Snare lower bass bound, ``0.0``-``1.0`` (default ``0.18``).
        snare_bass_max: Snare upper bass bound, ``0.0``-``1.0`` (default ``0.35``).
        snare_after_min: Timing-snare window start after a kept kick, seconds
            ``>= 0`` (default ``0.14``).
        snare_after_max: Timing-snare window end, ``>= snare_after_min`` (default ``0.23``).
        double_hit_interval: ``spikes`` only, ``>= 0``. Two candidates closer
            than ``min_interval`` are both kept when both are kicks (pass the
            ``min_bass``/``min_level_db`` kick rule; snares do not count) and
            they are at least this far apart; the later one's debug reason
            is ``"double hit"``. Each kick pairs at most once. ``None``
            (default) equals ``min_interval``, i.e. no double hits.
        analysis_audio: Optional path of the signal to analyze instead of
            ``audio_path`` (e.g. a Demucs stem). Onsets, beats, levels and the
            bass band all come from it, after scaling it so its peak equals
            the mix's peak (level gates keep their meaning); ``duration``
            always comes from ``audio_path``.
        beats: Optional external beat tracking, ``{"bpm": float, "beats":
            [...], "downbeats": [...]}`` (seconds), replacing librosa's
            ``beat_track`` in ``beats``/``drops`` modes and marking downbeats in
            every mode.
        cut_on: ``"beats"`` (default) or ``"downbeats"``: in ``beats`` mode,
            cut candidates are the downbeats only (then ``beat_step``
            applies). Without external downbeats, librosa downbeats are
            estimated as every 4th beat, phase chosen by the strongest summed
            onset + bass (only with ``debug`` or ``cut_on="downbeats"``;
            otherwise ``downbeats`` is empty).
        subdivide: ``beats`` mode only, ``>= 1``. Inserts ``subdivide - 1``
            evenly spaced points between each pair of consecutive grid points
            (tracked beats, or downbeats with ``cut_on="downbeats"``), for any
            tracker; ``2`` = 8th notes between quarter-note beats. Nothing is
            added after the last point or when fewer than two exist. The new
            points are ordinary candidates: ``beat_step`` counts them, and
            ``min_level_db``, ``min_energy``, ``min_interval`` and
            ``beat_offset`` apply to them. ``1`` (default) changes nothing;
            ignored in ``spikes``/``drops`` modes.
        snap_to_onset: Milliseconds, ``>= 0``. ``0`` (default) is off and
            changes nothing. Otherwise, after tracking, subdivision, gating
            and spacing, each kept cut moves to the strongest onset (drum hit)
            within +/- this many ms of its detection time, then
            ``beat_offset`` is added (see ``_snap_cuts``); no onset in the
            window keeps the cut. Onsets come from ``snap_audio`` when given
            (e.g. the drums stem), else from ``audio_path`` (the full mix,
            even when ``analysis_audio`` is set). Debug rows gain
            ``snap_ms``; the result gains ``snap_to_onset``.
        snap_audio: Optional signal to find snap onsets in (default: the mix).
        gate_audio: Optional signal (e.g. the Demucs drums stem) on which
            every candidate's ``onset`` and ``level_db`` are measured, peak-matched
            to the analyzed signal so dBFS gates keep their meaning; beats,
            spikes and bass still come from the analyzed signal. Snap onsets
            then come from it too. ``gate_source`` names it for the result
            (key ``gate_source``, only when not ``"mix"``).
        gate: ``"absolute"`` (default) gates only with ``min_level_db`` /
            ``min_energy``. ``"relative"`` additionally drops candidates whose
            ``drum_strength`` is below a percentile of their group's strengths:
            ``gate_main_percentile`` for main points, ``gate_percentile`` for
            inserted sub points (reason ``weak``). The result gains ``gate`` with the thresholds and
            debug rows gain ``strength``.
        gate_percentile: ``0``-``100``, sub points (default ``45``).
        gate_main_percentile: ``0``-``100``, main points (default ``0``: every
            main point passes this gate).
        density: ``beats`` mode only. Sections ``[{"start", "end",
            "density"}]`` (density ``half``/``beats``/``sub``, see
            ``_apply_density``); the grid is subdivided by at least 2 and
            points a section does not use are dropped (reason ``density``)
            before any other gate. ``None`` (default) changes nothing.
        lead_frames: ``>= 0`` whole frames at ``fps``. After snapping (and
            ``beat_offset``), every kept cut moves this many frames earlier,
            never onto the start or the previous cut (``_lead_cuts``). Debug
            rows gain ``lead``; the result gains ``lead_frames``/``fps``.
            ``0`` (default) changes nothing.
        fps: Output frame rate for ``lead_frames`` (default ``30``).
        drum_hits: ``src.drum_hits.classify`` output for the drums stem
            (``times``, ``strengths``, ``types``, ``type_strength``; with the
            bass stem also ``k808``, ``added_808``, ``bleed_kicks``).
        hit_types: With ``drum_hits``, the types that get cuts (``kick``,
            ``snare``, ``hat``). After every other gate, every live candidate
            gets its own chosen-type hit within ``+/-hit_window_ms`` or is
            dropped (``_assign_hits``: priority downbeats > beats > sub
            points, ``hit_percentiles`` thins sub points only); spacing keeps
            the stronger hit (``_space_hit_cuts``); kept cuts snap to their hit
            (replacing ``snap_to_onset``), then ``beat_offset`` and
            ``lead_frames`` apply as usual. Debug rows gain ``hit`` (types near
            every candidate, e.g. ``K+S``); the result gains ``hits`` (counts)
            and ``cut_hits`` (the chosen type of each interior cut).
            ``None`` (default) changes nothing.
        hit_percentiles: ``{type: 0-100}`` (default ``0`` each).
        hit_window_ms: ``> 0`` (default ``40``).
        attacks_808: ``src.drum_hits.attacks_808`` of the bass stem; ``spikes``
            mode with ``kick`` in ``hit_types`` only. Struck 808s become
            candidates of their own (``_add_808_attacks``); the result gains
            ``attacks_808`` with the decision on each. ``None`` changes nothing.
        steady_hits: ``spikes`` mode with both ``kick`` and ``snare`` in
            ``hit_types`` only: in a stretch without a cut, steady loud hits
            without a kick/snare label get cuts (``src.drum_hits.steady_hits``;
            debug reason ``steady``); the result then gains ``steady_hits``
            (the hit times of each series). ``False`` changes nothing.
        skip_doubles: with ``hit_types`` only: ``"pickup"`` and/or
            ``"repeat"``, the double kicks to drop after all other gates
            (``src.drum_hits.doubled_kicks``; debug reasons ``pickup`` and
            ``repeat``). ``None`` changes nothing.
        intro_onsets: ``src.drum_hits.low_onsets`` of the full mix; with
            ``attacks_808`` only. When the song's first cut is an 808, the
            onsets that carry the beat before it (``src.drum_hits.intro_beats``)
            get cuts too; the result gains ``intro_beats`` with the decision on
            each. ``None`` changes nothing.
        main_beats: ``spikes`` mode with ``hit_types`` and external ``beats``
            only: after all other gates, keep only the cuts on a tracked beat
            and whole rolls (``_keep_main_beats``; debug reason ``off beat``),
            plus snare-only hits on a free beat down to a level limit of their
            own (debug ``quiet snare``), also below ``min_level_db``; the result gains ``main_beats``. ``False`` changes nothing.

    Returns:
        dict with ``bpm`` (float), ``duration`` (float, seconds),
        ``cut_points`` (list of floats from 0.0 to duration) and
        ``clip_count`` (``len(cut_points) - 1``). ``drops`` mode also returns
        ``drops``: the detected ``[(drop_start, drop_end), ...]`` intervals
        (start snapped to a beat, before ``beat_offset``). When beats are
        known (``beats``/``drops`` modes, or external ``beats``) the result
        also has ``beats``, ``downbeats`` (seconds, before ``beat_offset``)
        and ``beat_tracker`` (``"librosa"`` or the external tracker name).
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if beat_step < 1:
        raise ValueError("beat_step must be >= 1")
    if isinstance(subdivide, bool) or int(subdivide) != subdivide or subdivide < 1:
        raise ValueError("subdivide must be an integer >= 1")
    subdivide = int(subdivide)
    if min_interval is not None and min_interval < 0:
        raise ValueError("min_interval must be >= 0")
    if not 0.0 <= min_energy <= 1.0:
        raise ValueError("min_energy must be between 0.0 and 1.0")
    if start_bpm is not None and start_bpm <= 0:
        raise ValueError("start_bpm must be > 0")
    if min_level_db is not None and not np.isfinite(min_level_db):
        raise ValueError("min_level_db must be a finite number")
    if target not in TARGETS:
        raise ValueError(f"target must be one of {TARGETS}, got {target!r}")
    if not 0.0 <= min_bass <= 1.0:
        raise ValueError("min_bass must be between 0.0 and 1.0")
    if not np.isfinite(snare_min_db):
        raise ValueError("snare_min_db must be a finite number")
    if not (0.0 <= snare_bass_min <= 1.0 and 0.0 <= snare_bass_max <= 1.0):
        raise ValueError("snare_bass_min and snare_bass_max must be between 0.0 and 1.0")
    if snare_bass_min > snare_bass_max:
        raise ValueError("snare_bass_min must be <= snare_bass_max")
    if double_hit_interval is not None and not (np.isfinite(double_hit_interval) and double_hit_interval >= 0):
        raise ValueError("double_hit_interval must be >= 0")
    if not (np.isfinite(snare_after_min) and np.isfinite(snare_after_max) and 0.0 <= snare_after_min):
        raise ValueError("snare_after_min and snare_after_max must be finite and >= 0")
    if snare_after_min > snare_after_max:
        raise ValueError("snare_after_min must be <= snare_after_max")
    if not (np.isfinite(snap_to_onset) and snap_to_onset >= 0):
        raise ValueError("snap_to_onset must be a finite number of milliseconds >= 0")
    if cut_on not in CUT_ON:
        raise ValueError(f"cut_on must be one of {CUT_ON}, got {cut_on!r}")
    if gate not in GATES:
        raise ValueError(f"gate must be one of {GATES}, got {gate!r}")
    for name, pct in (("gate_percentile", gate_percentile), ("gate_main_percentile", gate_main_percentile)):
        if not (np.isfinite(pct) and 0.0 <= pct <= 100.0):
            raise ValueError(f"{name} must be between 0 and 100")
    if isinstance(lead_frames, bool) or int(lead_frames) != lead_frames or lead_frames < 0:
        raise ValueError("lead_frames must be an integer >= 0")
    lead_frames = int(lead_frames)
    if not (np.isfinite(fps) and fps > 0):
        raise ValueError("fps must be > 0")
    if hit_types is not None:
        from src.drum_hits import TYPES

        bad = [k for k in hit_types if k not in TYPES]
        if bad or not hit_types:
            raise ValueError(f"hit_types must be a non-empty list of {TYPES}, got {hit_types!r}")
    if not (np.isfinite(hit_window_ms) and hit_window_ms > 0):
        raise ValueError("hit_window_ms must be > 0")
    if density is not None:
        for sec in density:
            if sec.get("density") not in DENSITIES:
                raise ValueError(f"density must be one of {DENSITIES}, got {sec.get('density')!r}")
    snare_rule = (snare_min_db, snare_bass_min, snare_bass_max) if snares and mode == "spikes" else None
    gates_set = min_level_db is not None or min_bass > 0.0
    level_gate = DEFAULT_MIN_LEVEL_DB if min_level_db is None else min_level_db

    y, sr = librosa.load(analysis_audio or audio_path, sr=None, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))
    if analysis_audio:
        # Duration comes from the mix; the stem is peak-matched to the mix so
        # dBFS level gates (min_level_db, snare_min_db) mean the same thing.
        y_mix, sr_mix = librosa.load(audio_path, sr=None, mono=True)
        duration = float(librosa.get_duration(y=y_mix, sr=sr_mix))
        y = y[: int(np.ceil(duration * sr))]
        stem_peak = float(np.max(np.abs(y))) if y.size else 0.0
        if stem_peak > 1e-9:
            y = y * (float(np.max(np.abs(y_mix))) / stem_peak)
        del y_mix
    if duration <= 0:
        raise ValueError(f"Audio file has no content: {audio_path}")

    # Onsets always come from the full-spectrum percussive component, so
    # sustained harmonic content does not smear the envelope.
    y_percussive = librosa.effects.percussive(y)
    onset_env = _onset_envelope(y_percussive, sr)
    onset_norm = _global_normalize(onset_env)

    y_gate = onset_gate = None
    if gate_audio:
        # Level and onset of each candidate come from the gate signal (e.g. the
        # drums stem), resampled to ``sr`` and peak-matched like analysis_audio.
        y_gate, _ = librosa.load(gate_audio, sr=sr, mono=True)
        y_gate = y_gate[: int(np.ceil(duration * sr))]
        gate_peak = float(np.max(np.abs(y_gate))) if y_gate.size else 0.0
        if gate_peak > 1e-9:
            y_gate = y_gate * (float(np.max(np.abs(y))) / gate_peak)
        onset_gate = _global_normalize(_onset_envelope(librosa.effects.percussive(y_gate), sr))

    # The bass band is computed separately from STFT bins of the full signal.
    need_bass = mode == "drops" or debug or min_bass > 0.0 or snare_rule is not None
    bass_raw = _bass_band(y, sr) if need_bass else np.zeros(0)
    bass_norm = _global_normalize(bass_raw)

    extra: dict = {}
    downbeat_times = np.zeros(0)
    if beats is not None:
        downbeat_times = np.asarray(beats.get("downbeats") or [], dtype=float)
    if mode == "spikes":
        if target == "bass":
            onset_norm = _global_normalize(_bass_onset_envelope(y_percussive, sr))
        bpm, times = _detect_spikes(onset_norm, sr)
        gap = 0.0 if min_interval is None else min_interval
        cands = _make_candidates(times, *_meas(y, onset_norm, y_gate, onset_gate), sr, bass_norm, gap=gap)
        _gate(cands, min_energy, min_bass, level_gate, snare_rule)
        alive = [c for c in cands if c.reason is None]
        if alive:
            dhi = gap if double_hit_interval is None else double_hit_interval
            double_hits = dhi < gap
            kept = set(_suppress_weaker_peaks(
                np.array([c.time for c in alive]), np.array([c.onset for c in alive]), gap,
                **({"kicks": np.array([c.tag is None for c in alive]), "double_hit_interval": dhi}
                   if double_hits else {})).tolist())
            prev = None
            for c in sorted(alive, key=lambda c: c.time):
                if c.time not in kept:
                    c.reason = "weaker neighbor"
                    continue
                if double_hits and prev is not None and c.time - prev < gap:
                    c.tag, c.gap = "double hit", dhi
                prev = c.time
    else:
        if beats is not None:
            beat_times = np.asarray(beats.get("beats") or [], dtype=float)
            bpm = float(beats.get("bpm") or _bpm_from_beats(beat_times))
            tracker = beats.get("tracker", "external")
        else:
            bpm, beat_times = _track_beats(onset_env, sr, start_bpm)
            tracker = "librosa"
        if downbeat_times.size == 0 and (debug or cut_on == "downbeats"):
            if bass_raw.size == 0:
                bass_raw = _bass_band(y, sr)
                bass_norm = _global_normalize(bass_raw)
            downbeat_times = _estimate_downbeats(beat_times, onset_norm, bass_norm, sr)
        extra.update(beats=[round(float(t), 6) for t in beat_times],
                     downbeats=[round(float(t), 6) for t in downbeat_times], beat_tracker=tracker)
        if mode == "drops":
            drops = _detect_drop_sections(_smooth(bass_raw, sr), sr, duration)
            times_kinds, snapped = _drop_cut_times(beat_times, drops, bass_raw, sr, every_beat=gates_set)
            if min_interval is None:
                gaps = {"outside": DROP_OUTSIDE_MIN_INTERVAL, "inside": DROP_INSIDE_MIN_INTERVAL}
            else:
                gaps = {"outside": min_interval, "inside": min_interval}
            gaps["hard"] = gaps["inside"]
            cands = []
            for t, kind in times_kinds:
                cands += _make_candidates([t], *_meas(y, onset_norm, y_gate, onset_gate), sr, bass_norm,
                                          gap=gaps[kind],
                                          hard=kind == "hard", energy_gated=kind == "outside")
            _gate(cands, min_energy, min_bass, level_gate)
            extra["drops"] = [(round(s, 6), round(e, 6)) for s, e in snapped]
        else:
            gap = 0.0 if min_interval is None else min_interval
            grid = downbeat_times if cut_on == "downbeats" else beat_times
            if density is not None:
                subdivide = max(subdivide, 2)
            grid, sub = _subdivide(grid, subdivide)
            cands = _make_candidates(grid[::beat_step], *_meas(y, onset_norm, y_gate, onset_gate), sr,
                                     bass_norm, gap=gap)
            for c, k in zip(cands, sub[::beat_step]):
                c.sub = int(k)
            if subdivide > 1:
                extra["subdivide"] = subdivide
            if density is not None:
                _apply_density(cands, density, downbeat_times)
                extra["density"] = [dict(s) for s in density]
            # Level gate only when passed explicitly; ``None`` keeps every beat.
            _gate(cands, min_energy, 0.0, min_level_db)

    if beats is not None and mode == "spikes":
        extra.update(beats=[round(float(t), 6) for t in beats.get("beats") or []],
                     downbeats=[round(float(t), 6) for t in downbeat_times],
                     beat_tracker=beats.get("tracker", "external"))
    if gate == "relative":
        extra["gate"] = {"mode": "relative", "percentile": gate_percentile,
                         "main_percentile": gate_main_percentile,
                         "groups": _relative_gate(cands, gate_percentile, gate_main_percentile)}
    if gate_audio:
        extra["gate_source"] = gate_source
    if downbeat_times.size:
        for c in cands:
            c.downbeat = bool(np.min(np.abs(downbeat_times - c.time)) <= DOWNBEAT_TOLERANCE)
    if hit_types:
        if drum_hits is None:
            raise ValueError("hit_types needs drum_hits (the classified drums stem)")
        from src.drum_hits import chosen_hits

        if attacks_808 is not None and mode == "spikes" and "kick" in hit_types:
            attacks_808 = [dict(a) for a in attacks_808]
            y_level = y if y_gate is None else y_gate
            loud = _peak_levels_db(y_level, sr, drum_hits["times"]) >= level_gate
            chosen = np.array([bool(t & set(hit_types)) for t in drum_hits["types"]], bool)
            new = _make_candidates([a["time"] for a in attacks_808],
                                   *_meas(y, onset_norm, y_gate, onset_gate), sr, bass_norm)
            taken = np.asarray(drum_hits["times"], float)[loud & chosen]
            drum_hits = _add_808_attacks(cands, new, attacks_808, drum_hits, taken, level_gate)
            extra["attacks_808"] = attacks_808
            if intro_onsets is not None:
                from src.drum_hits import intro_beats

                strikes = [a["time"] for a in attacks_808 if a["decision"] == "808"]
                first = strikes and (not taken.size or min(strikes) < taken.min())  # else drums carry the intro
                extra["intro_beats"] = rows = intro_beats(intro_onsets, strikes, level_gate) if first else []
                found = [dict(r, decision="808") for r in rows if r["decision"] == "beat"]
                new = _make_candidates([r["time"] for r in found],
                                       *_meas(y, onset_norm, y_gate, onset_gate), sr, bass_norm)
                drum_hits = _add_808_attacks(cands, new, found, drum_hits, taken, level_gate)
        strong = chosen_hits(drum_hits, list(hit_types), hit_percentiles)
        hit_all_t = np.asarray(drum_hits["times"], float)
        hit_all_s = np.asarray(drum_hits["strengths"], float)
        if drum_hits.get("matched") and "snare" in hit_types and (mode != "beats" or min_level_db is not None):
            hit_levels = _peak_levels_db(y if y_gate is None else y_gate, sr, hit_all_t)
            _revive_matched(cands, drum_hits, hit_levels, level_gate, hit_window_ms / 1000.0)
        _assign_hits(cands, drum_hits, list(hit_types), strong, hit_window_ms / 1000.0)
        if steady_hits and mode == "spikes" and {"kick", "snare"} <= set(hit_types):
            series = _keep_steady_hits(cands, drum_hits, duration, level_gate, hit_window_ms / 1000.0)
            if series:
                extra["steady_hits"] = series
        _space_hit_cuts(cands, duration, beat_offset, hit_all_s)
        if skip_doubles:
            from src.drum_hits import doubled_kicks

            kept = sorted((c for c in cands if c.reason is None), key=lambda c: hit_all_t[c.hit_index])
            names = {"K": "kick", "S": "snare", "H": "hat"}
            # The label the --debug table shows: every type within the hit window.
            labels = [{names[p[0]] for p in c.hit.upper().split("+") if p[:1] in names} for c in kept]
            for i, why in doubled_kicks([hit_all_t[c.hit_index] for c in kept], labels, skip_doubles).items():
                kept[i].reason = why
        if main_beats and mode == "spikes" and beats is not None:
            extra["main_beats"] = _keep_main_beats(cands, beats.get("beats") or [], drum_hits, duration, level_gate,
                                                   hit_window_ms / 1000.0)
        cut_points = [0.0] + sorted(round(c.cut_time, 6) for c in cands if c.reason is None) + [round(duration, 6)]
    else:
        cut_points = _space_cuts(cands, duration, beat_offset)
    if snare_rule is not None:
        cut_points = _add_timed_snares(cands, cut_points, duration, snare_after_min, snare_after_max, snare_min_db)
    snap = snap_to_onset > 0 or bool(hit_types)
    if snap and not hit_types:
        if y_gate is not None:
            y_snap, sr_snap = y_gate, sr
        elif snap_audio is None and not analysis_audio:
            y_snap, sr_snap = y, sr
        else:
            y_snap, sr_snap = librosa.load(snap_audio or audio_path, sr=None, mono=True)
        onset_times, onset_strengths = _onset_peaks(y_snap, sr_snap)
        cut_points = _snap_cuts(cands, duration, beat_offset, onset_times, onset_strengths,
                                snap_to_onset / 1000.0)
        extra["snap_to_onset"] = snap_to_onset
    if hit_types:
        cut_points = _snap_to_assigned(cands, duration, beat_offset, hit_all_t)
        from src.drum_hits import counts

        kept = sorted((c for c in cands if c.reason is None), key=lambda c: c.cut_time)
        extra["cut_hits"] = [c.hit_kind for c in kept]
        extra["hits"] = {"types": list(hit_types), "window_ms": hit_window_ms,
                         "percentiles": {k: float((hit_percentiles or {}).get(k, 0.0)) for k in hit_types},
                         "onsets": counts(drum_hits["types"]), "chosen_onsets": int(strong.sum()),
                         "cuts": {k: sum(c.hit_kind == k for c in kept) for k in hit_types}}
        if drum_hits.get("matched"):
            extra["hits"]["matched"] = {"onsets": len(drum_hits["matched"]),
                                        "cuts": sum(c.hit_index in drum_hits["matched"] for c in kept)}
        if "k808" in drum_hits:
            k808 = np.asarray(drum_hits["k808"], bool)
            extra["hits"]["k808"] = {"onsets": int(k808.sum()), "added": int(drum_hits.get("added_808", 0)),
                                     "bleed": int(drum_hits.get("bleed_kicks", 0)),
                                     "cuts": sum(bool(k808[c.hit_index]) and c.hit_kind == "kick" for c in kept)}
    if lead_frames:
        cut_points = _lead_cuts(cands, duration, lead_frames, fps)
        extra.update(lead_frames=lead_frames, fps=fps)
    result = {
        "bpm": round(bpm, 2),
        "duration": round(duration, 6),
        "cut_points": cut_points,
        "clip_count": len(cut_points) - 1,
        **extra,
    }
    if debug:
        result["debug"] = _debug_rows(cands, cut_points, subdivide if mode == "beats" else 1, snap,
                                      strength=gate == "relative", lead=lead_frames > 0,
                                      hit=bool(hit_types))
    return result


def _track_beats(onset_env: np.ndarray, sr: int, start_bpm: float | None) -> tuple[float, np.ndarray]:
    """Beat-track the percussive onset envelope (``trim=False``); returns ``(bpm, beat_times)``."""
    track_kwargs = {"onset_envelope": onset_env, "sr": sr, "units": "frames", "trim": False}
    if start_bpm is not None:
        track_kwargs["start_bpm"] = start_bpm
    tempo, beat_frames = librosa.beat.beat_track(**track_kwargs)
    beat_frames = np.asarray(beat_frames, dtype=int)
    return float(np.atleast_1d(tempo)[0]), librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP_LENGTH)


def _bpm_from_beats(beat_times: np.ndarray) -> float:
    """Tempo from the median inter-beat interval (``0.0`` with fewer than two beats)."""
    if beat_times.size < 2:
        return 0.0
    period = float(np.median(np.diff(beat_times)))
    return 60.0 / period if period > 0 else 0.0


def _estimate_downbeats(beat_times: np.ndarray, onset_norm: np.ndarray, bass_norm: np.ndarray,
                        sr: int, beats_per_bar: int = BEATS_PER_BAR) -> np.ndarray:
    """Every ``beats_per_bar``-th beat, phase = the one with the strongest summed onset + bass.

    librosa has no downbeat tracker; bars usually start on the strongest
    kick, so the phase whose beats carry the most onset and bass energy
    wins (ties: earliest phase). Fewer beats than one bar: first beat only.
    """
    if beat_times.size == 0:
        return np.zeros(0)
    if beat_times.size < beats_per_bar:
        return beat_times[:1].copy()
    weight = _frame_values(onset_norm, beat_times, sr) + _frame_values(bass_norm, beat_times, sr)
    scores = [float(np.mean(weight[p::beats_per_bar])) for p in range(beats_per_bar)]
    phase = int(np.argmax(scores))
    return beat_times[phase::beats_per_bar].copy()
