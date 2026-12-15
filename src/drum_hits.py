"""Drum-type hits (kick, snare/clap, hat) on the Demucs drums stem, for --hits.

The ``bands`` classifier looks at each onset of the drums stem (the same
peak-picked onsets --snap-to-onset uses) and measures, per frequency band,
how loud the band is just after the onset and how much it rose over the
moment before. Thresholds are relative to the song: a band counts as hit
when its post-onset level is within ``REL_DB`` of that band's
``REF_PERCENTILE`` over all onsets of the song, and it rose by at least
``RISE_DB``. Then:

* kick: the 30-150 Hz band is hit;
* snare (claps included): the 150 Hz-2 kHz band is hit together with a
  noise burst: the 2-6 kHz band is hit and within ``NOISE_REL_DB`` of the
  song's reference (a kick's beater click reaches that band too, but
  9-20 dB lower);
* hat: the >6 kHz band is hit and the onset is not a snare (a snare's
  noise also reaches above 6 kHz, so that alone is not a hat; a kick does
  not, so kick + hat together is ``K+H``).

An onset can carry several types (``K+H``: kick and hat together). Onsets
with no type are kept as untyped hits.
"""

from __future__ import annotations

import numpy as np

TYPES = ("kick", "snare", "hat")
LETTER = {"kick": "K", "snare": "S", "hat": "H"}
BANDS = {"low": (30.0, 150.0), "mid": (150.0, 2000.0), "noise": (2000.0, 6000.0), "high": (6000.0, 16000.0)}
TYPE_BAND = {"kick": "low", "snare": "mid", "hat": "high"}  # the band a type's strength is read from
N_FFT = 1024
HOP = 128
POST_SECONDS = 0.04  # after the onset: the hit itself
PRE_SECONDS = 0.03  # before the onset: what the hit has to rise over
REF_PERCENTILE = 90.0
REL_DB = 12.0
RISE_DB = 3.0
NOISE_REL_DB = 6.0  # snare noise burst: within this of the song's loud 2-6 kHz hits (kicks sit ~9-20 dB below)
CLASSIFIERS = ("bands",)


def parse_hit_types(text: str) -> list[str]:
    """``"kick"``, ``"kick,snare"``, ``"all"`` -> ordered list of types (``clap`` = snare, ``hats`` = hat)."""
    alias = {"kick": "kick", "kicks": "kick", "snare": "snare", "snares": "snare", "clap": "snare",
             "claps": "snare", "hat": "hat", "hats": "hat", "hihat": "hat", "hihats": "hat"}
    out: list[str] = []
    for part in str(text).replace("+", ",").split(","):
        p = part.strip().lower()
        if not p:
            continue
        if p == "all":
            names = list(TYPES)
        elif p in alias:
            names = [alias[p]]
        else:
            raise ValueError(f"unknown drum type {part.strip()!r} (use kick, snare, hat or all)")
        out += [n for n in names if n not in out]
    if not out:
        raise ValueError("--hits needs at least one of kick, snare, hat, all")
    return [t for t in TYPES if t in out]


def parse_strength_percentiles(text) -> dict[str, float]:
    """``"30"`` (every type) or ``"kick=30,snare=10"`` -> ``{type: percentile}`` (missing types: 0)."""
    out = {t: 0.0 for t in TYPES}
    if text is None or str(text).strip() == "":
        return out
    parts = [p.strip() for p in str(text).split(",") if p.strip()]
    for p in parts:
        if "=" in p:
            name, value = (s.strip() for s in p.split("=", 1))
            types = parse_hit_types(name)
        elif len(parts) == 1:
            types, value = list(TYPES), p
        else:
            raise ValueError(f"--hit-strength-percentile: expected TYPE=P in {p!r}")
        try:
            pct = float(value)
        except ValueError:
            raise ValueError(f"--hit-strength-percentile: {value!r} is not a number") from None
        if not (np.isfinite(pct) and 0.0 <= pct <= 100.0):
            raise ValueError("--hit-strength-percentile values must be between 0 and 100")
        for t in types:
            out[t] = pct
    return out


def label(types) -> str:
    """``{"kick", "snare"}`` -> ``"K+S"`` (fixed K, S, H order; empty for none)."""
    return "+".join(LETTER[t] for t in TYPES if t in types)


def _band_db(power: np.ndarray, freqs: np.ndarray, band: tuple[float, float]) -> np.ndarray:
    lo, hi = band
    mask = (freqs >= lo) & (freqs < hi)
    if not mask.any():
        return np.full(power.shape[1], -120.0)
    return 10.0 * np.log10(np.maximum(power[mask].sum(axis=0), 1e-12))


def band_features(y: np.ndarray, sr: int, times) -> dict[str, dict[str, np.ndarray]]:
    """Per band: ``post`` (dB just after each time) and ``rise`` (post minus just before)."""
    import librosa

    times = np.asarray(times, dtype=float)
    out = {b: {"post": np.zeros(times.size), "rise": np.zeros(times.size)} for b in BANDS}
    if times.size == 0 or y.size == 0:
        return out
    power = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    frames = np.clip(np.rint(times * sr / HOP).astype(int), 0, power.shape[1] - 1)
    post_n = max(1, int(round(POST_SECONDS * sr / HOP)))
    pre_n = max(1, int(round(PRE_SECONDS * sr / HOP)))
    lag = max(1, int(round(0.005 * sr / HOP)))  # skip the frames smeared over the attack
    for name, band in BANDS.items():
        db = _band_db(power, freqs, band)
        for i, f in enumerate(frames):
            post = db[f:min(f + post_n, db.size)]
            pre = db[max(0, f - lag - pre_n):max(0, f - lag)]
            p = float(post.max()) if post.size else -120.0
            out[name]["post"][i] = p
            out[name]["rise"][i] = p - (float(np.mean(pre)) if pre.size else -120.0)
    return out


def classify_features(feats: dict[str, dict[str, np.ndarray]]) -> tuple[list[set], dict[str, np.ndarray]]:
    """Types per onset and per-type strength (dB relative to the song's reference level)."""
    n = feats["low"]["post"].size
    rel, on = {}, {}
    for name, f in feats.items():
        ref = float(np.percentile(f["post"], REF_PERCENTILE)) if n else 0.0
        rel[name] = f["post"] - ref
        on[name] = (rel[name] >= -REL_DB) & (f["rise"] >= RISE_DB)
    types: list[set] = []
    for i in range(n):
        t = set()
        if on["low"][i]:
            t.add("kick")
        if on["mid"][i] and on["noise"][i] and rel["noise"][i] >= -NOISE_REL_DB:
            t.add("snare")
        if on["high"][i] and "snare" not in t:
            t.add("hat")
        types.append(t)
    return types, {t: rel[TYPE_BAND[t]] for t in TYPES}


def classify(y: np.ndarray, sr: int) -> dict:
    """Onsets of a drums signal with their types: ``{"times", "strengths", "types", "type_strength"}``.

    ``strengths`` are the normalized onset strengths, ``types`` a set per
    onset, ``type_strength[type]`` that type's band level relative to the
    song (dB, per onset), used by ``--hit-strength-percentile``.
    """
    from src.audio_analyzer import _onset_peaks

    times, strengths = _onset_peaks(y, sr)
    types, type_strength = classify_features(band_features(y, sr, times))
    return {"times": np.asarray(times, float), "strengths": np.asarray(strengths, float),
            "types": types, "type_strength": type_strength}


def counts(types: list[set]) -> dict[str, int]:
    """Onsets per type, plus ``untyped`` (a K+S onset counts for both kick and snare)."""
    out = {t: sum(t in s for s in types) for t in TYPES}
    out["untyped"] = sum(not s for s in types)
    return out


def chosen_hits(hits: dict, chosen: list[str], percentiles: dict[str, float] | None = None) -> np.ndarray:
    """Mask of onsets carrying a chosen type that also passes that type's strength percentile.

    The percentile of a type is taken over all onsets of that type in the
    song; ``0`` keeps every one.
    """
    n = len(hits["types"])
    keep = np.zeros(n, dtype=bool)
    percentiles = percentiles or {}
    for t in chosen:
        has = np.array([t in s for s in hits["types"]], dtype=bool)
        if not has.any():
            continue
        s = np.asarray(hits["type_strength"][t], float)
        thr = float(np.percentile(s[has], percentiles.get(t, 0.0)))
        keep |= has & (s >= thr - 1e-9)
    return keep
