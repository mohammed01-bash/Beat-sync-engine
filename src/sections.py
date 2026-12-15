"""Song structure: sections (intro/verse/chorus/drop/outro) via allin1 or a librosa fallback."""

from __future__ import annotations

import librosa
import numpy as np

from src import audio_analyzer as aa
from src.ai import available, require

METHODS = ("auto", "allin1", "librosa")
LABELS = ("intro", "verse", "chorus", "drop", "outro")
MIN_SECTION_SECONDS = 6.0  # librosa fallback: shortest section
KERNEL_SECONDS = 4.0  # half-width of the checkerboard kernel
FRAME_SECONDS = 0.25  # feature frame for the self-similarity matrix
QUIET_DB = 6.0  # intro/outro: this far below the loudest section
CHORUS_DB = 2.0  # chorus: within this of the loudest section
DROP_OVERLAP = 0.5  # share of a section covered by a bass drop to label it "drop"


def _checkerboard(half: int) -> np.ndarray:
    sign = np.sign(np.arange(-half, half) + 0.5)
    g = np.exp(-0.5 * (np.arange(-half, half) + 0.5) ** 2 / (0.5 * half) ** 2)
    return np.outer(sign * g, sign * g)


def novelty_curve(features: np.ndarray, half: int) -> np.ndarray:
    """Foote novelty of a (dims x frames) feature matrix: checkerboard over the cosine SSM."""
    n = features.shape[1]
    if n < 2 or half < 1:
        return np.zeros(n)
    f = features / (np.linalg.norm(features, axis=0, keepdims=True) + 1e-9)
    ssm = f.T @ f
    k = _checkerboard(half)
    padded = np.pad(ssm, half, mode="edge")
    nov = np.array([float(np.sum(padded[i:i + 2 * half, i:i + 2 * half] * k)) for i in range(n)])
    nov = np.maximum(nov, 0.0)
    return nov / nov.max() if nov.max() > 0 else nov


def pick_boundaries(novelty: np.ndarray, frame_seconds: float, duration: float,
                    min_section: float = MIN_SECTION_SECONDS) -> list[float]:
    """Strongest novelty peaks, greedily, at least ``min_section`` apart and from both ends."""
    if novelty.size == 0 or novelty.max() <= 0:
        return []
    thresh = float(novelty.mean() + 0.5 * novelty.std())
    peaks = [i for i in range(1, novelty.size - 1)
             if novelty[i] >= novelty[i - 1] and novelty[i] > novelty[i + 1] and novelty[i] >= thresh]
    chosen: list[float] = []
    for i in sorted(peaks, key=lambda i: -novelty[i]):
        t = i * frame_seconds
        if t < min_section or duration - t < min_section:
            continue
        if all(abs(t - c) >= min_section for c in chosen):
            chosen.append(t)
    return sorted(chosen)


def snap(t: float, beats: np.ndarray, downbeats: np.ndarray, period: float) -> float:
    """Nearest downbeat within one beat period, else nearest beat within half a period, else ``t``."""
    for grid, tol in ((downbeats, period), (beats, 0.5 * period)):
        if grid.size:
            g = float(grid[int(np.argmin(np.abs(grid - t)))])
            if abs(g - t) <= tol:
                return g
    return t


def label_sections(bounds: list[float], duration: float, loudness_db: np.ndarray,
                   drops: list[tuple[float, float]], frame_seconds: float) -> list[dict]:
    """Label ``[0, b1, ..., duration]`` spans from loudness and bass drops.

    ``drop``: at least ``DROP_OVERLAP`` of the section is inside a detected
    bass drop and the section is at least as loud as the median section. ``intro``/``outro``: first/last section at least ``QUIET_DB``
    below the loudest section. ``chorus``: within ``CHORUS_DB`` of
    the loudest section. Otherwise ``verse``.
    """
    edges = [0.0] + list(bounds) + [duration]
    spans = [(a, b) for a, b in zip(edges[:-1], edges[1:]) if b > a]
    levels = []
    for a, b in spans:
        lo, hi = int(a / frame_seconds), max(int(a / frame_seconds) + 1, int(b / frame_seconds))
        seg = loudness_db[lo:hi]
        levels.append(float(np.mean(seg)) if seg.size else -120.0)
    median, loudest = float(np.median(levels)), float(np.max(levels))
    out = []
    for i, ((a, b), lv) in enumerate(zip(spans, levels)):
        overlap = sum(max(0.0, min(b, e) - max(a, s)) for s, e in drops)
        if overlap >= DROP_OVERLAP * (b - a) and lv >= median:
            label = "drop"
        elif len(spans) > 1 and i == 0 and lv <= loudest - QUIET_DB:
            label = "intro"
        elif len(spans) > 1 and i == len(spans) - 1 and lv <= loudest - QUIET_DB:
            label = "outro"
        elif lv >= loudest - CHORUS_DB and len(spans) > 1:
            label = "chorus"
        else:
            label = "verse"
        out.append({"start": round(a, 6), "end": round(b, 6), "label": label, "loudness_db": round(lv, 2)})
    return out


def detect_sections_librosa(audio_path: str, beats=None, downbeats=None,
                            min_section: float = MIN_SECTION_SECONDS) -> list[dict]:
    """Novelty (chroma + MFCC self-similarity + loudness change) segmentation with energy labels."""
    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))
    if duration <= 0:
        return []
    hop = int(FRAME_SECONDS * sr)
    if y.size < 2 * hop or float(np.max(np.abs(y))) < 1e-6:
        return [{"start": 0.0, "end": round(duration, 6), "label": "verse", "loudness_db": -120.0}]
    chroma = librosa.feature.chroma_stft(y=y, sr=sr, hop_length=hop)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=hop, n_mfcc=13)
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    n = min(chroma.shape[1], mfcc.shape[1], rms.size)
    mfcc_z = (mfcc[:, :n] - mfcc[:, :n].mean(1, keepdims=True)) / (mfcc[:, :n].std(1, keepdims=True) + 1e-9)
    feats = np.vstack([chroma[:, :n], 0.5 * mfcc_z])
    loud = 20 * np.log10(np.maximum(rms[:n], 1e-6))
    half = max(1, int(round(KERNEL_SECONDS / FRAME_SECONDS)))
    nov = novelty_curve(feats, half)
    smooth = np.convolve(loud, np.ones(half) / half, mode="same")
    energy_change = np.abs(np.roll(smooth, -half // 2) - np.roll(smooth, half // 2))
    if energy_change.max() > 0:
        nov = nov + 0.5 * energy_change / energy_change.max()
    bounds = pick_boundaries(nov, FRAME_SECONDS, duration, min_section)

    if beats is None:
        _, beat_frames = librosa.beat.beat_track(y=y, sr=sr, trim=False)
        beats = librosa.frames_to_time(beat_frames, sr=sr)
    beats = np.asarray(beats, dtype=float)
    downbeats = np.asarray(downbeats if downbeats is not None else [], dtype=float)
    period = float(np.median(np.diff(beats))) if beats.size > 1 else 0.5
    bounds = sorted({round(snap(b, beats, downbeats, period), 6) for b in bounds})
    bounds = [b for b in bounds if 0.0 < b < duration]

    bass = aa._bass_band(y, sr)
    drops = aa._detect_drop_sections(aa._smooth(bass, sr), sr, duration)
    return label_sections(bounds, duration, loud, drops, FRAME_SECONDS)


def detect_sections_allin1(audio_path: str) -> list[dict]:
    """All-In-One music structure analyzer; labels kept, bass drops relabeled ``drop``."""
    allin1 = require("allin1", "--sections allin1", "allin1")
    result = allin1.analyze(audio_path)
    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    duration = float(librosa.get_duration(y=y, sr=sr))
    drops = aa._detect_drop_sections(aa._smooth(aa._bass_band(y, sr), sr), sr, duration)
    out = []
    for seg in result.segments:
        if seg.label in ("start", "end") or seg.end <= seg.start:
            continue
        overlap = sum(max(0.0, min(seg.end, e) - max(seg.start, s)) for s, e in drops)
        label = "drop" if overlap >= DROP_OVERLAP * (seg.end - seg.start) else str(seg.label)
        out.append({"start": round(float(seg.start), 6), "end": round(float(seg.end), 6), "label": label})
    return out


def detect_sections(audio_path: str, method: str = "auto", beats=None, downbeats=None) -> tuple[list[dict], str]:
    """Return ``(sections, method_used)``; ``auto`` uses allin1 when installed, else librosa."""
    if method not in METHODS:
        raise ValueError(f"section method must be one of {METHODS}, got {method!r}")
    if method == "allin1" or (method == "auto" and available("allin1")):
        return detect_sections_allin1(audio_path), "allin1"
    return detect_sections_librosa(audio_path, beats, downbeats), "librosa"
