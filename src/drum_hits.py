"""Drum-type hits (kick, snare/clap, hat) on the Demucs drums stem, for --hits.

The ``bands`` classifier looks at each onset of the drums stem (the same
peak-picked onsets --snap-to-onset uses) and measures, per frequency band,
how loud the band is just after the onset and how much it rose over the
moment before. Thresholds are relative to the song: a band counts as hit
when its post-onset level is within ``REL_DB`` of that band's
``REF_PERCENTILE`` over all onsets of the song, and it rose by at least
``RISE_DB``. Then:

* kick: the 30-150 Hz band is hit; when the hit also has a hat and no
  snare, the low band must rise by at least ``KICK_HAT_RISE_DB``, else it is
  just a hat over a low end that is still ringing;
* kick struck again before the last one died out (a fast roll): the low band
  is loud but can't rise; the hit has no other type, and its knock in the
  150 Hz-2 kHz band is hit and rises by at least ``KICK_AGAIN_RISE_DB``;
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
KICK_HAT_RISE_DB = 7.0  # K+H: loud hats over a ringing low end rise 3.2-4.9 dB, real ones 9.4+ (CLEAN_HITS_REPORT.md)
KICK_AGAIN_RISE_DB = 12.0  # mid-band rise: re-struck kicks 17-22 dB, bass moving under a kick <= 6.3 (LAST_HITS_REPORT.md)
NOISE_REL_DB = 6.0  # snare noise burst: within this of the song's loud 2-6 kHz hits (kicks sit ~9-20 dB below)
CLASSIFIERS = ("bands",)
MERGE_SECONDS = 0.04  # a bass-stem 808 attack and a drums-stem onset this close are one hit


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
            if feats["low"]["rise"][i] < KICK_HAT_RISE_DB:
                t.discard("kick")
        if (not t and rel["low"][i] >= -REL_DB and on["mid"][i]
                and feats["mid"]["rise"][i] >= KICK_AGAIN_RISE_DB):
            t.add("kick")
        types.append(t)
    return types, {t: rel[TYPE_BAND[t]] for t in TYPES}


# ---- --match-snares: hits that sound like the song's own snares/claps but missed a fixed threshold -----
# Thresholds measured on 21 songs, see REAL_HITS_REPORT.md.
MATCH_BANDS = 32  # mel bands, 200 Hz-16 kHz (above the kick/808 range)
MATCH_WINDOWS = ((0.0, 0.03), (0.03, 0.07))  # attack and body after the onset (s)
MATCH_FLOOR_DB = 50.0  # bands this far below the hit's loudest band count as silent
MATCH_NEAREST = 3  # distance to a group = median of the distances to its 3 nearest hits
MATCH_LEVEL_DB = 14.0  # only hits within this of the stem's peak are compared or relabelled
MATCH_MAX_DB = 3.4  # typical 90th percentile of a confirmed snare's distance to the song's other snares
MATCH_MARGIN_DB = 2.0  # closer to the snares than to hats and kicks by this (ambiguous group: <= 1.0)


def hit_spectra(y: np.ndarray, sr: int, times) -> np.ndarray:
    """Per hit, its spectrum shape (dB, overall level removed) over ``MATCH_WINDOWS``."""
    import librosa

    mel = librosa.feature.melspectrogram(y=y, sr=sr, n_fft=N_FFT, hop_length=HOP, n_mels=MATCH_BANDS,
                                         fmin=200.0, fmax=min(16000.0, sr / 2), power=2.0)
    db = 10.0 * np.log10(np.maximum(mel, 1e-10))
    out = np.zeros((len(times), MATCH_BANDS * len(MATCH_WINDOWS)))
    for i, t in enumerate(times):
        f = min(int(round(t * sr / HOP)), db.shape[1] - 1)
        for k, (a, b) in enumerate(MATCH_WINDOWS):
            lo = min(f + int(round(a * sr / HOP)), db.shape[1] - 1)
            hi = max(f + int(round(b * sr / HOP)), lo + 1)
            out[i, k * MATCH_BANDS:(k + 1) * MATCH_BANDS] = db[:, lo:hi].mean(axis=1)
    out = np.maximum(out, out.max(axis=1, keepdims=True) - MATCH_FLOOR_DB)
    return out - out.mean(axis=1, keepdims=True)


def _sound_groups(hits: dict, y: np.ndarray, sr: int, labels: dict[str, set], exact: set) -> tuple[np.ndarray, dict]:
    """``(loud, {name: mask})``: hits within ``MATCH_LEVEL_DB`` of the stem's peak, and those carrying each label.

    A group in ``exact`` takes hits with only that label, the others any hit that includes it.
    """
    from src.audio_analyzer import _peak_levels_db

    peak = 20.0 * np.log10(max(float(np.abs(y).max()), 1e-9))
    loud = _peak_levels_db(y, sr, np.asarray(hits["times"], float)) >= peak - MATCH_LEVEL_DB
    return loud, {g: np.array([bool(ok) and (t == want if g in exact else want <= t)
                               for ok, t in zip(loud, hits["types"])], bool) for g, want in labels.items()}


def _sound_distances(spec: np.ndarray, i: int, groups: dict) -> tuple[np.ndarray, dict[str, float]]:
    """Hit ``i``'s RMS dB distance to every hit, and to each group (median of its ``MATCH_NEAREST`` nearest)."""
    dist = np.sqrt(np.mean((spec - spec[i]) ** 2, axis=1))
    dist[i] = np.inf
    near = {g: np.sort(dist[m])[:MATCH_NEAREST] for g, m in groups.items()}
    return dist, {g: float(np.median(v)) if v.size else np.inf for g, v in near.items()}


# ---- hats labelled as snares: one hat sound whose mid band sits on the snare threshold ----------------
# Thresholds measured on 21 songs, see CLEAN_HITS_REPORT.md.
FALSE_SNARE_MAX_DB = 3.0  # as close as this to the song's hats (offbeat hats: <= 2.7; next S-only hits: >= 3.2)
FALSE_SNARE_MARGIN_DB = 2.0  # and closer to them than to the K+S backbeat by this (offbeat hats: >= 3.1; next: 0.6)

STRICT_SPREAD_PERCENTILE = 90.0  # --strict-snares: a hat may be as far from the song's hats as 90% of them are


def drop_false_snares(hits: dict, y: np.ndarray, sr: int, strict: bool = False) -> dict:
    """Relabel an S-only hit as hat when it is the same sound as the song's own hats, not its backbeat snare.

    A bright hat with some mid band can fall on either side of the fixed snare
    thresholds, so one sound is labelled ``S`` on some hits and ``H`` on others.
    An S-only hit becomes a hat when it is within ``FALSE_SNARE_MAX_DB`` of the
    song's hats (``_sound_distances``) and at least ``FALSE_SNARE_MARGIN_DB``
    closer to them than to its confirmed backbeat snare, the ``K+S`` hits.
    Songs with fewer than ``MATCH_NEAREST`` hats or ``K+S`` hits are left
    alone. ``strict`` (``--strict-snares``) widens the first limit to the
    spread of the song's own hats (``STRICT_SPREAD_PERCENTILE`` of each hat's
    distance to the others), for songs whose hats vary more than 3 dB.
    Returns ``hits`` itself when nothing changes.
    """
    times = np.asarray(hits["times"], float)
    if times.size == 0 or y.size == 0:
        return hits
    loud, groups = _sound_groups(hits, y, sr, {"hat": {"hat"}, "backbeat": {"kick", "snare"}}, exact={"hat"})
    if min(m.sum() for m in groups.values()) < MATCH_NEAREST:
        return hits
    spec = hit_spectra(y, sr, times)
    limit = FALSE_SNARE_MAX_DB
    if strict:
        spread = [_sound_distances(spec, i, groups)[1]["hat"] for i in np.flatnonzero(groups["hat"])]
        limit = max(limit, float(np.percentile(spread, STRICT_SPREAD_PERCENTILE)))
    false = set()
    for i in np.flatnonzero(loud):
        if hits["types"][i] != {"snare"}:
            continue
        _, d = _sound_distances(spec, i, groups)
        if d["hat"] <= limit and d["backbeat"] - d["hat"] >= FALSE_SNARE_MARGIN_DB:
            false.add(int(i))
    if not false:
        return hits
    return {**hits, "types": [{"hat"} if i in false else t for i, t in enumerate(hits["types"])]}


def match_snares(hits: dict, y: np.ndarray, sr: int) -> dict:
    """Relabel hat/untyped hits that clearly are the song's own snare or clap (``--match-snares``).

    The band thresholds of ``classify_features`` are fixed, so a slightly
    quieter or duller copy of the snare can miss one of them. Each loud hit
    without a kick or snare label is compared (RMS dB difference of
    ``hit_spectra``) with the song's confirmed snares, hats and kicks. It
    becomes a snare when it is within ``MATCH_MAX_DB`` of the snares and at
    least ``MATCH_MARGIN_DB`` closer to them than to the hats and the kicks.
    A song with fewer than ``MATCH_NEAREST`` snares or hats is left alone:
    there is nothing to tell the two apart with.

    Returns ``hits`` itself when nothing changes, else a copy with ``matched``
    (``{hit index: indices of the snares it matched}``).
    """
    times = np.asarray(hits["times"], float)
    if times.size == 0 or y.size == 0:
        return hits
    types = hits["types"]
    loud, group = _sound_groups(hits, y, sr, {t: {t} for t in TYPES}, exact={"hat", "kick"})
    if min(group["snare"].sum(), group["hat"].sum()) < MATCH_NEAREST:
        return hits
    spec = hit_spectra(y, sr, times)
    matched = {}
    for i in np.flatnonzero(loud):
        if types[i] & {"kick", "snare"}:
            continue
        dist, d = _sound_distances(spec, i, group)
        if d["snare"] <= MATCH_MAX_DB and min(d["hat"], d["kick"]) - d["snare"] >= MATCH_MARGIN_DB:
            snares = np.flatnonzero(group["snare"])
            matched[int(i)] = [int(j) for j in snares[np.argsort(dist[snares])[:MATCH_NEAREST]]]
    if not matched:
        return hits
    return {**hits, "types": [{"snare"} if i in matched else t for i, t in enumerate(types)], "matched": matched}


def classify(y: np.ndarray, sr: int, y_bass: np.ndarray | None = None, snares_by_match: bool = False,
             strict_snares: bool = False) -> dict:
    """Onsets of a drums signal with their types: ``{"times", "strengths", "types", "type_strength"}``.

    ``strengths`` are the normalized onset strengths, ``types`` a set per
    onset, ``type_strength[type]`` that type's band level relative to the
    song (dB, per onset), used by ``--hit-strength-percentile``.

    With ``y_bass`` (the Demucs bass stem at the same ``sr``), 808 kicks are
    merged in by ``add_808``; the result then also has ``k808`` (one bool per
    onset), ``bleed_kicks`` and ``added_808`` when anything changed. Songs
    where nothing changes get the drums-only result unchanged.
    S-only hits that are really the song's hats are always relabelled
    (``drop_false_snares``, wider with ``strict_snares``); ``snares_by_match`` then runs ``match_snares``,
    both on the drums-only result.
    """
    from src.audio_analyzer import _onset_peaks

    times, strengths = _onset_peaks(y, sr)
    feats = band_features(y, sr, times)
    types, type_strength = classify_features(feats)
    hits = {"times": np.asarray(times, float), "strengths": np.asarray(strengths, float),
            "types": types, "type_strength": type_strength}
    hits = drop_false_snares(hits, y, sr, **({"strict": True} if strict_snares else {}))
    if snares_by_match:
        hits = match_snares(hits, y, sr)
    if y_bass is not None:
        hits = add_808(hits, feats, y, y_bass, sr)
    return hits


# ---- 808 kicks (Demucs puts them in the bass stem, or splits them across both) ------------------------
LOW_RISE_DB = 6.0  # an 808 attack: the low band of drums + bass jumps at least this much
LOW_REL_DB = 12.0  # ... to within this of that low band's loud level (P95 over the song)
REAL_KICK_DB = 12.0  # a drums-stem kick is real when its low band is within this of the bass stem's and the low end's
AUDIBLE_DB = 24.0  # the bass stem takes part only when its low band is within this of the drums stem's
AFTER_KICK_SECONDS = 0.12  # bass rising this soon after a real kick is that kick's layer or sidechain swell
SAME_808_SECONDS = 0.09  # a low attack this soon after the previous one is the same 808 note swelling again


def _low_db(y: np.ndarray, sr: int) -> np.ndarray:
    """30-150 Hz level per ``HOP`` frame (dB), the ``band_features`` STFT."""
    import librosa

    power = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    return _band_db(power, librosa.fft_frequencies(sr=sr, n_fft=N_FFT), BANDS["low"])


def low_attacks(y_low: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(times, strengths, level_db)`` of sharp attacks in the 30-150 Hz band of ``y_low``.

    Peak-picked positive change of the band level; an attack is kept when
    the band rises at least ``LOW_RISE_DB`` over the 30 ms before it and
    reaches within ``LOW_REL_DB`` of the band's P95, so a sustained or
    decaying 808 (no new attack) gives nothing. ``strengths`` are the rises
    normalized to the largest, ``level_db`` the level relative to the P95.
    """
    import librosa

    empty = (np.zeros(0), np.zeros(0), np.zeros(0))
    if y_low.size == 0 or not np.any(y_low):
        return empty
    db = _low_db(y_low, sr)
    flux = np.maximum(0.0, np.diff(db, prepend=db[0]))
    peak = float(flux.max())
    if peak <= 0:
        return empty
    frames = np.asarray(librosa.onset.onset_detect(onset_envelope=flux / peak, sr=sr, hop_length=HOP), int)
    ref = float(np.percentile(db, 95))
    post_n = max(1, int(round(POST_SECONDS * sr / HOP)))
    pre_n = max(1, int(round(PRE_SECONDS * sr / HOP)))
    lag = max(1, int(round(0.005 * sr / HOP)))
    out = []
    for f in frames:
        post = float(db[f:f + post_n].max())
        pre = db[max(0, f - lag - pre_n):max(0, f - lag)]
        rise = post - (float(pre.mean()) if pre.size else -120.0)
        if rise >= LOW_RISE_DB and post >= ref - LOW_REL_DB:
            out.append((f * HOP / sr, rise, post - ref))
    if not out:
        return empty
    t, r, lv = (np.array(v, float) for v in zip(*out))
    return t, r / r.max(), lv


# --cut-808: the bass stem's 808 attacks as cuts of their own. Measured on stillloveyou, see LAST_HITS_REPORT.md.
CLICK_BAND = (150.0, 500.0)  # a struck 808 clicks here; a slide or a swell of the held note does not
CLICK_RISE_DB = 13.0  # struck: >= 14.8 dB over the 30 ms before; slides, swells and drum bleed: <= 11.9
CLICK_SECONDS = 0.06  # the click is fully in within this of its first rise
CANDIDATE_RISE_DB = 3.0  # smaller rises are not even candidates
NOTE_SECONDS = 0.25  # an 808's low end builds up within this after the click ...
NOTE_LOW_REL_DB = 15.0  # ... to within this of the bass stem's loud level (P95); struck 808s reach -12.4 or more
SILENT_DB = 40.0
BASS_LEVEL_SECONDS = 0.1  # the level of an attack: peak of the bass stem over this


def attacks_808(y_bass: np.ndarray, sr: int) -> list[dict]:
    """Every possible 808 kick of the bass stem, in time order, with the decision on it.

    Each has ``time``, ``level_db`` (peak of the bass stem as it is in the
    mix), ``click_db`` (rise in ``CLICK_BAND``), ``low_db`` (30-150 Hz level
    relative to the stem's P95) and ``decision``: ``808`` for a struck note
    (a click of ``CLICK_RISE_DB`` with a low end under it), else ``slide or
    swell`` (the pitch or level moves, nothing is struck), ``no low end`` or
    ``same note`` (less than ``SAME_808_SECONDS`` after a struck one).
    """
    import librosa

    if y_bass.size == 0 or not np.any(y_bass):
        return []
    power = np.abs(librosa.stft(y_bass, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    bands = {"click": _band_db(power, freqs, CLICK_BAND), "low": _band_db(power, freqs, BANDS["low"])}
    # Near silence counts as SILENT_DB under the loud level, so a soft note out of silence is no "click".
    bands = {k: np.maximum(db, np.percentile(db, 95) - SILENT_DB) for k, db in bands.items()}
    low_ref = float(np.percentile(bands["low"], 95))
    post_n, pre_n = (max(1, int(round(s * sr / HOP))) for s in (POST_SECONDS, PRE_SECONDS))
    lag, note_n = max(1, int(round(0.005 * sr / HOP))), int(round(NOTE_SECONDS * sr / HOP))

    def peaks(db):
        flux = np.maximum(0.0, np.diff(db, prepend=db[0]))
        if flux.max() <= 0:
            return []
        return [int(f) for f in librosa.onset.onset_detect(onset_envelope=flux / flux.max(), sr=sr, hop_length=HOP,
                                                           delta=0.02, wait=5)]

    def rise(db, f):
        return float(db[f:f + post_n].max() - db[max(0, f - lag - pre_n):max(1, f - lag)].mean())

    out, struck = [], -np.inf
    for f in sorted({f for db in bands.values() for f in peaks(db) if rise(db, f) >= CANDIDATE_RISE_DB}):
        t, click = f * HOP / sr, rise(bands["click"], f)
        low = float(bands["low"][f:f + note_n].max()) - low_ref
        i = int(t * sr)
        level = 20.0 * np.log10(max(float(np.abs(y_bass[i:i + int(BASS_LEVEL_SECONDS * sr)]).max(initial=0.0)), 1e-6))
        if t - struck < SAME_808_SECONDS:
            decision = "same note"
        elif click < CLICK_RISE_DB:
            decision = "slide or swell"
        elif low < -NOTE_LOW_REL_DB:
            decision = "no low end"
        else:
            decision, struck = "808", t
            # The centered STFT sees a strike half a window early; it reaches half its amplitude at the strike.
            seg = bands["click"][f:f + max(1, int(round(CLICK_SECONDS * sr / HOP)))]
            t = (f + int(np.argmax(seg >= seg.max() - 6.0))) * HOP / sr
        out.append({"time": t, "level_db": level, "click_db": click, "low_db": low, "decision": decision})
    return out


# --cut-808: Demucs moves some of a ringing 808 into the drums stem, where it looks like a new kick. In the full
# mix nothing starts there. Measured on 18 songs, see INTRO_808_REPORT.md.
RINGING_MEAN_RISE_DB = 3.0  # mean rise of the four bands in the mix (falls count as 0): bleed <= 2.6, next kick 3.3
RINGING_MAX_RISE_DB = 9.0  # and no single band rises this much (bleed: <= 6.8)


def drop_ringing_808(hits: dict, attacks: list[dict], y_mix: np.ndarray, y_bass: np.ndarray, sr: int,
                     level_gate: float) -> tuple[dict, list[dict]]:
    """Take the labels off drums-stem kicks that are only a struck 808 still ringing: ``(hits, rows)``.

    Such a hit has a kick label, comes after a struck 808 (``attacks``) that is
    loud enough for its own cut (``level_gate``) and whose low end has stayed
    in the bass stem ever since, and starts nothing in the
    full mix: no band rises there. ``rows`` lists them (``time``, ``label``,
    ``rise_db``, ``mean_rise_db``, ``since_808``). ``hits`` is not modified.
    """
    import librosa

    struck = np.array([a["time"] for a in attacks if a["decision"] == "808" and a["level_db"] >= level_gate])
    times = np.asarray(hits["times"], float)
    if not struck.size or not times.size or not y_mix.size or not y_bass.size:
        return hits, []
    power = np.abs(librosa.stft(y_bass, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    low = _band_db(power, librosa.fft_frequencies(sr=sr, n_fft=N_FFT), BANDS["low"])
    ringing = low >= np.percentile(low, 95) - NOTE_LOW_REL_DB
    rise = np.array([f["rise"] for f in band_features(y_mix, sr, times).values()])
    types, rows = list(hits["types"]), []
    for i, t in enumerate(times):
        before = struck[struck < t - MERGE_SECONDS]
        if "kick" not in types[i] or not before.size:
            continue
        # A new note can cancel the old one for a moment: look once its low end is built up.
        a, b = (int(round(x * sr / HOP)) for x in (min(before[-1] + AFTER_KICK_SECONDS, t), t))
        top, mean = float(rise[:, i].max()), float(np.maximum(rise[:, i], 0.0).mean())
        if ringing[a:b + 1].all() and top < RINGING_MAX_RISE_DB and mean < RINGING_MEAN_RISE_DB:
            rows.append({"time": float(t), "label": label(types[i]), "rise_db": top, "mean_rise_db": mean,
                         "since_808": float(t - before[-1])})
            types[i] = set()
    return ({**hits, "types": types} if rows else hits), rows


# --intro-beats: the beat of an intro that ends in 808s, from the low end of the full mix. Measured on stillloveyou,
# see INTRO_808_REPORT.md.
INTRO_CANDIDATE_RISE_DB = 9.0  # smaller low-band rises are not listed
INTRO_RISE_DB = 13.0  # a beat's low band rises this much in the mix (beats: >= 13.8; other onsets on a step: <= 9.9)
INTRO_SECTION_SECONDS = 1.0  # its level is relative to the loudest moment within this
STEP_SECONDS = 0.025  # a gap between two 808s is the same step as another one within this
STEP_SHARE = 0.15  # a step is a gap that makes up at least this share of the gaps (steps: 25% and 69%; next gap: 3%)
STEP_MIN_COUNT = 3


def low_onsets(y_mix: np.ndarray, sr: int, until: float) -> list[dict]:
    """Onsets before ``until`` where the low band of the full mix rises: ``time``, ``low_rise_db``, ``level_db``.

    ``level_db`` is the peak at the onset relative to the loudest moment within
    ``INTRO_SECTION_SECONDS`` (and before ``until``, where the drop starts), so
    a quiet intro is judged by its own loudness.
    """
    import librosa

    end = int(max(0.0, until - STEP_SECONDS) * sr)
    if not np.any(y_mix[:end]):
        return []
    power = np.abs(librosa.stft(y_mix, n_fft=N_FFT, hop_length=HOP, center=True)) ** 2
    low = _band_db(power, librosa.fft_frequencies(sr=sr, n_fft=N_FFT), BANDS["low"])
    # Digital silence is as quiet as SILENT_DB under the loud level: a soft note out of it is not a jump.
    low = np.maximum(low, np.percentile(low, 95) - 2 * SILENT_DB)
    post_n, pre_n, lag = (max(1, int(round(x * sr / HOP))) for x in (POST_SECONDS, PRE_SECONDS, 0.005))
    rise = np.zeros(low.size)
    for f in range(lag + pre_n, low.size - post_n):
        rise[f] = low[f:f + post_n].max() - low[f - lag - pre_n:f - lag].mean()
    env = librosa.onset.onset_strength(y=librosa.effects.percussive(y_mix), sr=sr, hop_length=HOP)
    env = np.pad(env, (0, max(0, low.size - env.size)))
    n = int(INTRO_SECTION_SECONDS * sr)
    out = []
    for f in np.flatnonzero(rise >= INTRO_CANDIDATE_RISE_DB):
        a = max(0, f - post_n)
        if f != a + int(np.argmax(rise[a:f + post_n + 1])):
            continue
        g = max(0, f - lag)  # the low band rises early (centered STFT): the attack is the first strong onset peak
        seg = env[g:f + post_n + 1]
        g += next(k for k in range(seg.size) if seg[k] >= 0.9 * seg.max()
                  and (k + 1 == seg.size or seg[k + 1] <= seg[k]))
        i = int(g * HOP)
        if i >= end:
            break
        near = np.abs(y_mix[max(0, i - int(0.02 * sr)):min(end, i + int(0.05 * sr))]).max(initial=0.0)
        section = np.abs(y_mix[max(0, i - n):min(end, i + n)]).max(initial=0.0)
        out.append({"time": g * HOP / sr, "low_rise_db": float(rise[f]),
                    "level_db": float(20.0 * np.log10(max(near, 1e-6) / max(section, 1e-6)))})
    return out


def common_steps(times) -> list[float]:
    """The gaps that keep coming back between consecutive ``times``, most common first."""
    gaps = np.diff(np.sort(np.asarray(times, float)))
    total, steps = gaps.size, []
    while gaps.size:
        close = np.abs(gaps[:, None] - gaps[None, :]) <= STEP_SECONDS
        group = close[int(np.argmax(close.sum(axis=1)))]
        if group.sum() < max(STEP_MIN_COUNT, STEP_SHARE * total):
            break
        steps.append(float(np.median(gaps[group])))
        gaps = gaps[~group]
    return steps


def intro_beats(onsets: list[dict], strikes, level_gate: float) -> list[dict]:
    """``--intro-beats``: the ``low_onsets`` before the first 808 of ``strikes``, with the decision on each.

    Walks back from the first 808, one of the song's own 808 steps
    (``common_steps``) at a time. A step only counts when a real onset is there,
    with a strong low end and loud enough in its own section
    (``level_gate``); at the first step without one the walk ends. Nothing is
    ever placed between onsets.
    """
    strikes = np.sort(np.asarray(strikes, float))
    if not strikes.size:
        return []
    rows = [dict(o, decision="not on an 808 step") for o in onsets if o["time"] < strikes[0] - STEP_SECONDS]
    for r in rows:
        if r["low_rise_db"] < INTRO_RISE_DB:
            r["decision"] = "weak low end"
        elif r["level_db"] < level_gate:
            r["decision"] = "too quiet for its section"
    steps, at = common_steps(strikes), float(strikes[0])
    while True:
        found = None
        for step in steps:
            near = [r for r in rows if r["decision"] == "not on an 808 step"
                    and abs(r["time"] - (at - step)) <= STEP_SECONDS]
            if near:
                found = min(near, key=lambda r: abs(r["time"] - (at - step)))
                break
        if found is None:
            return rows
        found["decision"], at = "beat", found["time"]


def add_808(hits: dict, feats: dict, y_drums: np.ndarray, y_bass: np.ndarray, sr: int) -> dict:
    """Merge 808 kicks into the drums-stem ``hits``; ``k808`` marks them.

    Demucs puts an 808 in the bass stem, or splits it (the thump in the drums
    stem, where percussive onset detection misses a smooth low attack, the
    tail in the bass stem). Only when the bass stem carries low end (its
    30-150 Hz P95 within ``AUDIBLE_DB`` of the drums stem's):

    * a drums-stem kick whose low band is more than ``REAL_KICK_DB`` below the
      bass stem's at the same moment, or below the P95 of drums + bass (the
      song's low end), is 808 bleed or leakage: ``kick`` is removed;
    * every attack of the 30-150 Hz band of drums + bass (``low_attacks``)
      with no real drums-stem kick from ``AFTER_KICK_SECONDS`` before it to
      ``MERGE_SECONDS`` after it (layered under a kick, or the bass swelling
      back after a sidechained kick) is an 808 kick: merged into the nearest
      drums-stem onset within +/-``MERGE_SECONDS`` (one hit; ``kick`` and
      ``k808`` added there) or added as a new onset.
      An attack less than ``SAME_808_SECONDS`` after the previous attack
      (the one that started the note) is the same 808 note swelling in two
      steps, not a new kick.

    A real drums-stem kick always wins. Returns ``hits`` itself when nothing
    changed, so songs with real kicks and no 808 keep their exact result.
    """
    n = min(y_drums.size, y_bass.size)
    if n == 0:
        return hits
    d_db, b_db = _low_db(y_drums[:n], sr), _low_db(y_bass[:n], sr)
    if float(np.percentile(b_db, 95)) < float(np.percentile(d_db, 95)) - AUDIBLE_DB:
        return hits
    times = np.asarray(hits["times"], float)
    types = [set(t) for t in hits["types"]]
    d_low = np.asarray(feats["low"]["post"], float)
    b_at = band_features(y_bass, sr, times)["low"]["post"]
    low_ref = float(np.percentile(_low_db(y_drums[:n] + y_bass[:n], sr), 95))
    real = np.array(["kick" in t and d_low[i] >= max(b_at[i], low_ref) - REAL_KICK_DB
                     for i, t in enumerate(types)], bool)
    bleed = [i for i, t in enumerate(types) if "kick" in t and not real[i]]
    for i in bleed:
        types[i].discard("kick")

    a_times, a_strengths, a_level = low_attacks(y_drums[:n] + y_bass[:n], sr)
    real_t = times[real]
    k808 = np.zeros(times.size, dtype=bool)
    kick_level = np.asarray(hits["type_strength"]["kick"], float).copy()
    added = []
    anchor = -np.inf
    for t, st, lv in zip(a_times, a_strengths, a_level):
        if t - anchor < SAME_808_SECONDS - 1e-9:  # the same note: its low end swells in two steps
            continue
        anchor = t
        if real_t.size and np.any((real_t >= t - AFTER_KICK_SECONDS - 1e-9) & (real_t <= t + MERGE_SECONDS + 1e-9)):
            continue
        near = np.flatnonzero(np.abs(times - t) <= MERGE_SECONDS + 1e-9)
        if near.size:
            i = int(near[np.argmin(np.abs(times[near] - t))])
            types[i].add("kick")
            k808[i] = True
            kick_level[i] = lv
        else:
            added.append((float(t), float(st), float(lv)))
    if not bleed and not k808.any() and not added:
        return hits
    out_t = list(times) + [a[0] for a in added]
    out_s = list(np.asarray(hits["strengths"], float)) + [a[1] for a in added]
    types += [{"kick"} for _ in added]
    flags = list(k808) + [True] * len(added)
    ts = {k: list(np.asarray(v, float)) + [-120.0] * len(added) for k, v in hits["type_strength"].items()}
    ts["kick"] = list(kick_level) + [a[2] for a in added]
    order = np.argsort(np.asarray(out_t), kind="stable")
    extra = {}
    if hits.get("matched"):  # follow the hits to their new positions
        new = {int(old): k for k, old in enumerate(order)}
        extra["matched"] = {new[i]: [new[j] for j in js] for i, js in hits["matched"].items()}
    return {**extra, "times": np.asarray(out_t, float)[order], "strengths": np.asarray(out_s, float)[order],
            "types": [types[i] for i in order],
            "type_strength": {k: np.asarray(v, float)[order] for k, v in ts.items()},
            "k808": np.asarray(flags, dtype=bool)[order], "bleed_kicks": len(bleed), "added_808": len(added)}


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


# ---- --steady-hits: a hat or untyped hit that carries the beat alone ------------------------------------
# Thresholds measured on 46 songs, see SONG_LIMIT_REPORT.md.
STEADY_STRETCH_SECONDS = 2.5  # only where no cut falls for at least this long
STEADY_MIN_HITS = 5
STEADY_MIN_GAP = 0.5  # s between two of them; also how far around a hit the others are compared
STEADY_GAP_TOLERANCE = 0.05  # a gap may differ this much from the series' own (measured: <= 2%)
STEADY_STAND_OUT_DB = 6.0  # louder than every other drum hit around it (measured: >= 8.3; single hats elsewhere <= 2.4)
STEADY_LEVEL_DROP_DB = 5.0  # at most this far under the level limit (measured: <= 3.1; quieter hat patterns >= 9)
STEADY_WEAK_DROP_DB = 15.0  # one weaker real hit between two loud ones: within this of the series (12.7; next 27.7)


def steady_hits(times, levels, plain, cut_times, duration: float, level_gate: float) -> list[list[int]]:
    """Series of steady, loud hits in stretches without a cut: lists of indices into ``times``.

    ``times``/``levels`` are all drum onsets in time order, ``plain`` marks the
    ones without a kick or snare label and ``cut_times`` the cuts so far. In a
    stretch of ``STEADY_STRETCH_SECONDS`` without a cut, a plain hit counts
    when it stands ``STEADY_STAND_OUT_DB`` over every other onset within
    ``STEADY_MIN_GAP`` and is at most ``STEADY_LEVEL_DROP_DB`` under
    ``level_gate``. ``STEADY_MIN_HITS`` of them the same gap apart make a
    series. One weaker hit may sit between two loud ones when it is a real
    onset on that step; an empty step ends the series, nothing is ever placed
    on it.
    """
    times, levels = np.asarray(times, float), np.asarray(levels, float)
    plain = np.asarray(plain, bool)
    edges = [0.0, *sorted(float(t) for t in cut_times), float(duration)]
    out: list[list[int]] = []
    for a, b in zip(edges, edges[1:]):
        if b - a < STEADY_STRETCH_SECONDS:
            continue
        clear = []
        for i in np.flatnonzero(plain & (times > a) & (times < b)):
            near = np.abs(times - times[i]) <= STEADY_MIN_GAP
            near[i] = False
            if not near.any() or levels[i] - levels[near].max() >= STEADY_STAND_OUT_DB:
                clear.append(int(i))
        loud = [i for i in clear if levels[i] >= level_gate - STEADY_LEVEL_DROP_DB]

        def on_step(pool, t, gap):
            i = min(pool, key=lambda i: abs(times[i] - t), default=None)
            return i if i is not None and abs(times[i] - t) <= STEADY_GAP_TOLERANCE * gap else None

        found = []
        for k, first in enumerate(loud):
            for second in loud[k + 1:]:
                series, strong = [first, second], 2
                if times[second] - times[first] < STEADY_MIN_GAP:
                    continue
                while True:
                    gap = (times[series[-1]] - times[first]) / (len(series) - 1)
                    i = on_step(loud, times[series[-1]] + gap, gap)
                    if i is not None:
                        series.append(i)
                        strong += 1
                        continue
                    weak = on_step(clear, times[series[-1]] + gap, gap)
                    after = None if weak is None else on_step(loud, times[weak] + gap, gap)
                    if after is None or levels[weak] < np.median(levels[series]) - STEADY_WEAK_DROP_DB:
                        break
                    series += [weak, after]
                    strong += 1
                if strong >= STEADY_MIN_HITS:
                    found.append(series)
        used: set[int] = set()
        for series in sorted(found, key=len, reverse=True):
            if not used & set(series):
                used |= set(series)
                out.append(series)
    return sorted(out)


# ---- --skip-doubles: one cut for two hits that are felt as one -----------------------------------------
DOUBLES = ("pickup", "repeat")
DOUBLE_SECONDS = 0.2  # a pickup kick is at most this long before its snare; cuts closer than this can be a roll
REPEAT_MAX_SECONDS = 0.32  # a repeated kick comes DOUBLE_SECONDS to this long after the first one
ROLL_CUTS = 3  # this many cuts less than DOUBLE_SECONDS apart are a roll


def parse_doubles(text) -> list[str]:
    """``"pickup"``, ``"repeat"`` or ``"pickup,repeat"`` -> list in that order (``None``/``off``: empty)."""
    parts = [p.strip().lower() for p in str(text or "").split(",") if p.strip()]
    if parts in ([], ["off"]):
        return []
    bad = [p for p in parts if p not in DOUBLES]
    if bad:
        raise ValueError(f"unknown value {bad[0]!r} (use pickup, repeat or pickup,repeat)")
    return [d for d in DOUBLES if d in parts]


def doubled_kicks(times, labels, which) -> dict[int, str]:
    """Cuts ``--skip-doubles`` drops: ``{index: "pickup" or "repeat"}``.

    ``times`` are the hit times of the cuts in order, ``labels`` their drum
    types. *pickup*: a kick without a snare, at most ``DOUBLE_SECONDS`` before
    a snare, with no other cut that close to either. *repeat*: a kick without a
    snare ``DOUBLE_SECONDS`` to ``REPEAT_MAX_SECONDS`` after the cut before it,
    when that one is a kick too and stays. ``ROLL_CUTS`` or more cuts less than
    ``DOUBLE_SECONDS`` apart are a roll: none of them is ever dropped.
    """
    t = np.asarray(times, float)
    eps = 1e-6
    roll: set[int] = set()
    start = 0
    for i in range(1, t.size + 1):
        if i == t.size or t[i] - t[i - 1] >= DOUBLE_SECONDS - eps:
            if i - start >= ROLL_CUTS:
                roll |= set(range(start, i))
            start = i
    kick = [("kick" in k and "snare" not in k) for k in labels]
    out: dict[int, str] = {}
    if "pickup" in which:
        for i in range(t.size - 1):
            alone = (i == 0 or t[i] - t[i - 1] > DOUBLE_SECONDS + eps) and \
                (i + 2 >= t.size or t[i + 2] - t[i + 1] > DOUBLE_SECONDS + eps)
            if i not in roll and kick[i] and "snare" in labels[i + 1] and alone and t[i + 1] - t[i] <= DOUBLE_SECONDS + eps:
                out[i] = "pickup"
    if "repeat" in which:
        left = [i for i in range(t.size) if i not in out]
        for a, i in zip(left, left[1:]):
            if a not in out and i not in roll and kick[i] and "kick" in labels[a] \
                    and DOUBLE_SECONDS - eps <= t[i] - t[a] <= REPEAT_MAX_SECONDS + eps:
                out[i] = "repeat"
    return out
