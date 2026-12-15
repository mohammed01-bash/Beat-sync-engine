"""Neural beat + downbeat tracking: Beat This! or madmom (both optional)."""

from __future__ import annotations

import numpy as np

from src.ai import require

TRACKERS = ("librosa", "beatthis", "madmom")
BEAT_THIS_CHECKPOINT = "final0"


def _bpm(beats: np.ndarray) -> float:
    if beats.size < 2:
        return 0.0
    period = float(np.median(np.diff(beats)))
    return 60.0 / period if period > 0 else 0.0


def _result(beats, downbeats, tracker: str) -> dict:
    beats = np.sort(np.asarray(beats, dtype=float).ravel())
    downbeats = np.sort(np.asarray(downbeats, dtype=float).ravel())
    return {"bpm": round(_bpm(beats), 2), "beats": beats.tolist(), "downbeats": downbeats.tolist(),
            "tracker": tracker}


def _beat_this(audio_path: str) -> dict:
    inference = require("beat_this.inference", "--beat-tracker beatthis", "beat-this")
    import librosa

    signal, sr = librosa.load(audio_path, sr=None, mono=True)
    tracker = inference.Audio2Beats(checkpoint_path=BEAT_THIS_CHECKPOINT, device="cpu", dbn=False)
    beats, downbeats = tracker(signal, sr)
    return _result(beats, downbeats, "beatthis")


def _madmom(audio_path: str) -> dict:
    downbeats_mod = require("madmom.features.downbeats", "--beat-tracker madmom", "madmom")
    activations = downbeats_mod.RNNDownBeatProcessor()(audio_path)
    tracked = downbeats_mod.DBNDownBeatTrackingProcessor(beats_per_bar=[3, 4], fps=100)(activations)
    tracked = np.asarray(tracked, dtype=float).reshape(-1, 2)
    return _result(tracked[:, 0], tracked[tracked[:, 1] == 1, 0], "madmom")


def track(audio_path: str, tracker: str) -> dict | None:
    """``{"bpm", "beats", "downbeats", "tracker"}`` from a neural tracker; ``None`` for librosa.

    ``librosa`` returns ``None`` so ``analyze_beats`` keeps its own tracker.
    Raises ``MissingDependencyError`` when the package isn't installed.
    """
    if tracker not in TRACKERS:
        raise ValueError(f"beat tracker must be one of {TRACKERS}, got {tracker!r}")
    if tracker == "librosa":
        return None
    return _beat_this(audio_path) if tracker == "beatthis" else _madmom(audio_path)
