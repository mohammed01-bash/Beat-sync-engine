"""--auto: pick analysis settings from the song itself (tempo, mode, gates, spacing, density)."""

from __future__ import annotations

from dataclasses import dataclass, field

import librosa
import numpy as np

from src import audio_analyzer as aa
from src.ai import available

STYLES = ("fast", "medium", "smooth")
# Per style: preferred mode when the song has no drop, level-gate percentile of the
# song's own candidate levels, min-interval in beat periods, beat step (beats mode).
STYLE_TABLE = {
    "fast": {"mode": "spikes", "level_pct": 30.0, "interval_beats": 0.45, "beat_step": 1},
    "medium": {"mode": "beats", "level_pct": 40.0, "interval_beats": 0.9, "beat_step": 1},
    "smooth": {"mode": "beats", "level_pct": 50.0, "interval_beats": 1.9, "beat_step": 2},
}
TEMPO_RANGE = (60.0, 200.0)  # candidate tempos outside this are never chosen
OFFBEAT_RATIO = 0.6  # off-beats this strong (vs on-beats) mean the faster tempo is real


@dataclass
class AutoChoice:
    dest: str
    value: object
    why: str
    user_value: object = None
    overridden: bool = False
    shown: str | None = None  # table text when ``value`` alone would hide what is really used


@dataclass
class AutoResult:
    style: str
    tempo: float
    choices: list[AutoChoice] = field(default_factory=list)

    def values(self) -> dict:
        """Auto-chosen values only (options the user set are left out)."""
        return {c.dest: c.value for c in self.choices if not c.overridden}


TRACKER_PREFERENCE = (("madmom", "madmom.features.downbeats"), ("beatthis", "beat_this.inference"))


def best_tracker() -> tuple[str, str]:
    """``(tracker, why)``: the best installed beat tracker (madmom > beatthis > librosa).

    librosa's tracker can lock onto a 3:2 tempo (e.g. 117 for a 176 BPM
    song), which no half/double check can repair, so --auto prefers a
    neural tracker when one is installed. madmom is preferred because it is
    much faster on CPU than Beat This!.
    """
    for name, module in TRACKER_PREFERENCE:
        if available(module):
            return name, f"best installed tracker ({name}; preference madmom > beatthis > librosa)"
    return "librosa", ("no neural tracker installed (requirements-ai.txt); librosa may lock onto "
                       "a 3:2 tempo, check the result")


AUTO_SNAP_MS = 40.0
AUTO_LEAD_FRAMES = 2
AUTO_SPIKES_MIN_LEVEL_DB = -5.0  # --auto in spikes mode: highest level gate on the drums stem
# Songs whose drums stem has one much louder spike sit lower as a whole: the gate follows the level of
# their own kicks and snares (SONG_LIMIT_REPORT.md).
SONG_LEVEL_PERCENTILE = 90.0  # the song's loud kicks/snares
SONG_LEVEL_DROP_DB = 4.0  # a cut may be this much quieter than them
SONG_LEVEL_FLOOR_DB = -12.0  # never lower: below this the stem holds mostly bleed


def song_level_limit(levels) -> tuple[float, str]:
    """``(limit, why)``: the level gate for a song from the levels (dBFS) of its own kick/snare hits.

    ``min(-5, P90 - 4)``, never below -12 dB. Without hits: -5.
    """
    levels = np.asarray(levels, float)
    top = AUTO_SPIKES_MIN_LEVEL_DB
    if levels.size == 0:
        return top, f"no kick/snare hits to measure: standard {top:g}"
    p90 = float(np.percentile(levels, SONG_LEVEL_PERCENTILE))
    loud = f"loud kicks/snares (P{SONG_LEVEL_PERCENTILE:g} of {levels.size}) at {p90:.1f} dB"
    own = p90 - SONG_LEVEL_DROP_DB
    if own >= top:
        return top, f"{loud}: standard {top:g}"
    if own < SONG_LEVEL_FLOOR_DB:
        return SONG_LEVEL_FLOOR_DB, f"{loud}: lowest limit allowed is {SONG_LEVEL_FLOOR_DB:g}"
    return round(own, 2), f"{loud}, quieter than usual: {SONG_LEVEL_DROP_DB:g} dB below them instead of {top:g}"


def adaptive_choices(user_set: set | frozenset = frozenset(), user_values: dict | None = None,
                     hits: bool = False, mode: str = "beats") -> list[AutoChoice]:
    """The fixed adaptive settings ``--auto`` turns on, as table rows.

    Beat This! tracker, drums-stem gate source, relative gate, section
    density, 40 ms onset snap and a 2-frame lead. Beat This! falls back to
    ``best_tracker`` and the drums stem to the mix when their optional
    packages are missing. With ``hits`` (the user passed --hits) the drum-type
    filter replaces the relative gate. With ``mode="spikes"`` (plain
    ``--auto``) the drums stem itself is analyzed, there is no relative gate
    and no section density: every loud kick/snare gets its cut, and (with
    ``hits``) ``--match-snares`` and ``--steady-hits`` are on. Options in
    ``user_set`` keep the user's value.
    """
    user_values = user_values or {}
    if available("beat_this.inference"):
        tracker = ("beatthis", "Beat This! neural beats + downbeats")
    else:
        name, why = best_tracker()
        tracker = (name, "Beat This! not installed; " + why)
    if available("demucs.pretrained"):
        source = ("drums", "Level/Onset from the Demucs drums stem: vocals and synths cannot pass")
    else:
        source = ("mix", "Demucs not installed (requirements-ai.txt): gate measured on the mix")
    if mode == "spikes":
        on_drums = source[0] == "drums"
        rows = [
            ("beat_tracker", tracker[0], tracker[1] + " (tempo and Bar column; no cut comes from the grid)"),
            ("analyze_on", source[0], "onsets of the Demucs drums stem are the candidates" if on_drums else source[1]),
            ("gate_source", *source),
            ("gate", "absolute", "one level limit (min-level-db), no percentile thinning"),
            ("density", "off", "no beat grid to thin"),
        ]
        if hits:
            rows.append(("match_snares", True, "hits that match the song's own snares/claps count as snares (S*)"))
            rows.append(("steady_hits", True, "steady loud hits without a kick/snare label get cuts where nothing else does"))
    else:
        rows = [
            ("beat_tracker", *tracker),
            ("gate_source", *source),
            ("gate", "absolute", "your --hits picks the cuts instead of the relative gate") if hits else
            ("gate", "relative", "keep points above the song's own strength percentile, beats and sub points apart"),
            ("density", "auto", "section energy picks every 2nd beat / beats / beats + sub points"),
        ]
    rows += [
        ("snap_to_onset", AUTO_SNAP_MS, "move kept cuts to the strongest drum hit within +/-40 ms"),
        ("lead_frames", AUTO_LEAD_FRAMES, "new shot on screen 2 frames before the hit"),
    ]
    out = []
    for dest, value, why in rows:
        if dest in user_set:
            out.append(AutoChoice(dest, user_values.get(dest), why, user_values.get(dest), True))
        else:
            out.append(AutoChoice(dest, value, why))
    return out


def half_double_check(beat_times: np.ndarray, onset_norm: np.ndarray, sr: int, bpm: float) -> tuple[float, float, str]:
    """``(tempo, offbeat_ratio, reason)``: is the tracked tempo the pulse, or its double?

    The weaker of the two alternating beat phases is compared with the
    stronger one: if alternate beats carry at least ``OFFBEAT_RATIO`` of the
    onset strength, every beat is a real hit and the tracked tempo stands;
    otherwise the pulse is the half tempo (one phase dominates). A tempo
    below ``TEMPO_RANGE[0] * 1.5`` is checked for doubling the same way, with
    the half-beats as the off-beats.
    """
    if beat_times.size < 4 or bpm <= 0:
        return bpm, 1.0, "too few beats to check half/double tempo"
    if bpm < 90.0:  # slow: are the midpoints between beats strong (double tempo)?
        mids = 0.5 * (beat_times[:-1] + beat_times[1:])
        on = float(np.mean(aa._frame_values(onset_norm, beat_times, sr)))
        off = float(np.mean(aa._frame_values(onset_norm, mids, sr)))
        ratio = off / on if on > 0 else 0.0
        if ratio >= OFFBEAT_RATIO and bpm * 2 <= TEMPO_RANGE[1]:
            return bpm * 2, ratio, f"half-beats carry {ratio:.2f} of beat strength: doubled to {bpm * 2:.1f}"
        return bpm, ratio, f"half-beats carry only {ratio:.2f} of beat strength: kept {bpm:.1f}"
    strengths = aa._frame_values(onset_norm, beat_times, sr)
    even, odd = float(np.mean(strengths[0::2])), float(np.mean(strengths[1::2]))
    ratio = min(even, odd) / max(even, odd) if max(even, odd) > 0 else 1.0
    if ratio < OFFBEAT_RATIO:
        if bpm / 2 >= TEMPO_RANGE[0]:
            return bpm / 2, ratio, (f"alternate beats carry only {ratio:.2f} of the strength: "
                                    f"half-time pulse {bpm / 2:.1f}")
        return bpm, ratio, (f"alternate beats carry {ratio:.2f} of the strength, but half "
                            f"({bpm / 2:.1f}) is below {TEMPO_RANGE[0]:.0f}: kept {bpm:.1f}")
    return bpm, ratio, f"alternate beats carry {ratio:.2f} of the strength: every beat is a hit, kept {bpm:.1f}"


def choose(audio_path: str, style: str = "medium", user_set: set | frozenset = frozenset(),
           user_values: dict | None = None, beats: dict | None = None,
           tracker: tuple[str, str | None] | None = None,
           analysis_audio: str | None = None, adaptive: dict | None = None,
           drum_hits: dict | None = None) -> AutoResult:
    """Analyze ``audio_path`` and choose settings for ``style``.

    ``user_set`` holds dest names set explicitly (command line or preset):
    their rows are reported with the user's value and never changed; a
    user ``start_bpm`` seeds librosa's tracker and skips the half/double
    check, so derived spacing follows the user's tempo. With
    external ``beats`` (neural tracker), their tempo and beat times are used.
    ``analysis_audio`` (a stem) is measured instead of the mix, peak-matched
    to the mix exactly like ``analyze_beats`` does, so the chosen level gate
    fits the signal that will be analyzed. ``tracker`` = ``(name, why)`` adds a ``beat_tracker`` row (``why`` ``None``:
    no row, the tracker was chosen by the user). ``adaptive`` holds the effective
    ``gate`` and ``density``: ``density="auto"`` forces beats mode and spacing
    for its sub points, ``gate="relative"`` leaves ``min_level_db`` unset
    (the percentile gate replaces it). ``adaptive["mode"] == "spikes"`` (plain
    --auto) fixes spikes mode, no spacing and the level gate: ``song_level_limit``
    of the onset peaks that carry a kick or snare of ``drum_hits`` (the
    classified drums stem), or ``AUTO_SPIKES_MIN_LEVEL_DB`` without
    ``drum_hits``, which the caller leaves out when the drums stem is not what
    is analyzed and gated.
    """
    adaptive = adaptive or {}
    if style not in STYLES:
        raise ValueError(f"style must be one of {STYLES}, got {style!r}")
    user_values = user_values or {}
    table = STYLE_TABLE[style]
    y, sr = librosa.load(audio_path, sr=None, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))
    if duration <= 0:
        raise ValueError(f"Audio file has no content: {audio_path}")
    if analysis_audio:
        mix_peak = float(np.max(np.abs(y)))
        y, sr = librosa.load(analysis_audio, sr=None, mono=True)
        y = y[: int(np.ceil(duration * sr))]
        stem_peak = float(np.max(np.abs(y))) if y.size else 0.0
        if stem_peak > 1e-9:
            y = y * (mix_peak / stem_peak)
    onset_env = aa._onset_envelope(librosa.effects.percussive(y), sr)
    onset_norm = aa._global_normalize(onset_env)
    user_bpm = user_values.get("start_bpm") if "start_bpm" in user_set else None
    if beats is not None and beats.get("beats"):
        beat_times = np.asarray(beats["beats"], dtype=float)
        bpm = float(beats.get("bpm") or aa._bpm_from_beats(beat_times))
        source = beats.get("tracker", "external")
    else:
        # A tempo the user gave seeds the tracker, exactly as the analysis will.
        bpm, beat_times = aa._track_beats(onset_env, sr, user_bpm)
        source = "librosa" if user_bpm is None else f"librosa seeded with your {user_bpm:g}"
    if user_bpm is not None:
        tempo, tempo_why = bpm, "your --start-bpm is trusted: no half/double check"
    else:
        tempo, _, tempo_why = half_double_check(beat_times, onset_norm, sr, bpm)
    period = 60.0 / tempo if tempo > 0 else 0.5

    bass = aa._bass_band(y, sr)
    drops = aa._detect_drop_sections(aa._smooth(bass, sr), sr, duration)
    result = AutoResult(style=style, tempo=round(tempo, 2))

    def add(dest, value, why):
        if dest in user_set:
            result.choices.append(AutoChoice(dest, user_values.get(dest), why, user_values.get(dest), True))
        else:
            result.choices.append(AutoChoice(dest, value, why))

    if tracker is not None and tracker[1] is not None:
        add("beat_tracker", tracker[0], tracker[1])
    sub = int(user_values.get("subdivide") or 1) if "subdivide" in user_set else 1
    density_auto = adaptive.get("density") == "auto"
    if density_auto:
        sub = max(sub, 2)
    plain_spikes = adaptive.get("mode") == "spikes"
    if plain_spikes:
        mode = "spikes"
        mode_why = "cut on the drum hits themselves, not on the beat grid"
    elif density_auto:
        mode = "beats"
        mode_why = "--density auto needs the beat grid (sub points in loud sections)"
    elif sub > 1:
        mode = "beats"
        mode_why = f"your --subdivide {sub} needs the beat grid"
    elif drops and style != "smooth":
        mode = "drops"
        mode_why = f"{len(drops)} bass drop(s) detected (first at {drops[0][0]:.1f}s): section-adaptive pacing"
    else:
        mode = table["mode"]
        mode_why = ("no bass drop; " if not drops else "smooth style ignores drops; ") + \
            {"spikes": "fast style cuts on transients", "beats": f"{style} style cuts on the beat grid"}[mode]
    add("mode", mode, mode_why)
    effective_mode = user_values.get("mode", mode) if "mode" in user_set else mode

    add("start_bpm", round(tempo, 1), f"tracked {bpm:.1f} BPM ({source}); {tempo_why}")

    if effective_mode == "spikes":
        _, times = aa._detect_spikes(onset_norm, sr)
        kind = "onset peaks"
    else:
        times = aa._subdivide(beat_times, sub)[0] if effective_mode == "beats" else beat_times
        kind = "beats" if sub == 1 or effective_mode != "beats" else f"1/{sub}-beat points"
    levels = aa._peak_levels_db(y, sr, times) if len(times) else np.zeros(0)
    if plain_spikes:
        limit, limit_why = AUTO_SPIKES_MIN_LEVEL_DB, "only loud hits"
        if drum_hits is not None:
            # Same times and levels as the gate itself compares.
            ks = np.array([t for t, k in zip(drum_hits["times"], drum_hits["types"]) if k & {"kick", "snare"}])
            on_hit = [ks.size > 0 and np.min(np.abs(ks - t)) <= AUTO_SNAP_MS / 1000.0 + 1e-9 for t in times]
            limit, limit_why = song_level_limit(levels[np.array(on_hit, bool)])
        n = int(np.sum(levels >= limit))
        add("min_level_db", limit, f"{limit_why}; {n} of {levels.size} {kind} reach {limit:g} dBFS")
    elif adaptive.get("hits"):
        add("min_level_db", None, "--hits: drum-type hits pick the cuts, no level gate")
    elif adaptive.get("gate") == "relative":
        add("min_level_db", None, "--gate relative: the per-song strength percentile replaces the level gate")
    elif levels.size:
        pct = table["level_pct"]
        gate = round(float(np.percentile(levels, pct)), 1)
        add("min_level_db", gate,
            f"{pct:.0f}th percentile of {levels.size} {kind} levels "
            f"(median {np.median(levels):.1f} dBFS, max {levels.max():.1f})")
    else:
        add("min_level_db", None, f"no {kind} found: level gate left off")

    level = result.choices[-1]
    if level.value is None and effective_mode != "beats":  # analyze_beats falls back to its own gate
        level.shown = f"{aa.DEFAULT_MIN_LEVEL_DB:g}"
        level.why = f"{effective_mode} mode default; auto sets none ({level.why})"

    if plain_spikes:
        add("min_interval", 0.0, "every hit gets its cut, no spacing")
    elif effective_mode == "drops":
        add("min_interval", None, "drops mode: section defaults (0.25 s outside, 0.12 s inside drops)")
    else:
        div = sub if effective_mode == "beats" else 1
        mi = round(table["interval_beats"] * period / div, 3)
        add("min_interval", mi, f"{table['interval_beats']} x beat period {period:.3f}s at {tempo:.1f} BPM"
            + (f" / --subdivide {div}" if div > 1 else ""))

    if effective_mode == "beats" and density_auto:
        add("beat_step", 1, "--density auto sets the pacing per section (the step would count sub points)")
    elif effective_mode == "beats":
        step = table["beat_step"]
        add("beat_step", step, "cut every beat" if step == 1 else f"cut every {step} beats ({style} style)")
    return result


def format_table(result: AutoResult) -> str:
    """``Setting | Value | Why`` table; user-set rows say so."""
    rows = [(c.dest.replace("_", "-"), c.shown or ("unset" if c.value is None else str(c.value)),
             ("set by you (auto: " + c.why + ")") if c.overridden else c.why) for c in result.choices]
    w1 = max([len("Setting")] + [len(r[0]) for r in rows])
    w2 = max([len("Value")] + [len(r[1]) for r in rows])
    header = f"{'Setting':<{w1}} | {'Value':<{w2}} | Why"
    lines = [f"Auto settings (style: {result.style}, tempo {result.tempo:.1f} BPM)", header, "-" * len(header)]
    lines += [f"{a:<{w1}} | {b:<{w2}} | {c}" for a, b, c in rows]
    return "\n".join(lines)
