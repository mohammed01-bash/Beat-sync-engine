"""--density auto: per-section cut density from the song's sections and their energy."""

from __future__ import annotations

import librosa
import numpy as np

HIGH_DB = 2.0  # within this of the loudest section: high energy (beats + sub points)
LOW_DB = 6.0  # this far below the loudest section: low energy
LOW_LABELS = ("intro", "outro", "break", "breakdown")  # low when also below the high band
HALF_MAX_BPM = 120.0  # low sections cut every 2nd beat only above this tempo, else every beat
DENSITY_TEXT = {"sub": "beats + sub points", "beats": "beats", "half": "every 2nd beat"}


def section_energy(audio_path: str, sections: list[dict]) -> list[float]:
    """Mean RMS loudness (dB) of the mix inside each section (``-120`` for an empty span)."""
    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    out = []
    for s in sections:
        seg = y[int(s["start"] * sr):int(s["end"] * sr)]
        rms = float(np.sqrt(np.mean(seg.astype(float) ** 2))) if seg.size else 0.0
        out.append(round(20.0 * np.log10(max(rms, 1e-6)), 2))
    return out


def classify(label: str, rel_db: float, bpm: float) -> tuple[str, str]:
    """``(energy, density)`` for a section ``rel_db`` dB relative to the loudest one.

    ``high`` (a ``drop`` label, or within ``HIGH_DB`` of the loudest
    section) gets ``sub`` (beats + inserted points); ``low`` (``LOW_DB`` or
    more below, or an intro/outro/break label below the high band) gets
    ``half`` (every 2nd beat) above ``HALF_MAX_BPM``, else ``beats``, so calm
    shots never get longer than about a second; anything else is ``normal``
    with ``beats``.
    """
    label = (label or "").lower()
    if label == "drop" or rel_db >= -HIGH_DB:
        return "high", "sub"
    if rel_db <= -LOW_DB or label in LOW_LABELS:
        return "low", "half" if bpm > HALF_MAX_BPM else "beats"
    return "normal", "beats"


def plan_density(sections: list[dict], energies: list[float], bpm: float) -> list[dict]:
    """Sections with ``energy_db``, ``rel_db``, ``energy`` and ``density`` added."""
    if not sections:
        return []
    loudest = max(energies)
    out = []
    for s, e in zip(sections, energies):
        energy, density = classify(s.get("label", ""), e - loudest, bpm)
        out.append({"start": float(s["start"]), "end": float(s["end"]), "label": s.get("label", ""),
                    "energy_db": e, "rel_db": round(e - loudest, 2), "energy": energy, "density": density})
    return out


def density_sections(audio_path: str, method: str = "auto", beats=None, downbeats=None,
                     bpm: float | None = None) -> tuple[list[dict], str]:
    """Detect sections (``src.sections``) and choose each one's density; returns ``(plan, method)``."""
    from src.sections import detect_sections

    sections, used = detect_sections(audio_path, method, beats=beats, downbeats=downbeats)
    if bpm is None:
        b = np.asarray(beats if beats is not None else [], dtype=float)
        bpm = 60.0 / float(np.median(np.diff(b))) if b.size > 1 else 120.0
    return plan_density(sections, section_energy(audio_path, sections), bpm), used


def format_section_table(plan: list[dict], method: str = "") -> str:
    """``Start | End | Label | Energy | Rel | Density`` table for ``--debug``."""
    head = f"{'Start':>7} | {'End':>7} | {'Label':<7} | {'Energy(dB)':>10} | {'Rel':>6} | Density"
    lines = [f"Density sections ({method or 'given'}):", head, "-" * len(head)]
    for s in plan:
        lines.append(f"{s['start']:7.2f} | {s['end']:7.2f} | {str(s['label'])[:7]:<7} | "
                     f"{s['energy_db']:10.2f} | {s['rel_db']:+6.1f} | {s['energy']}: "
                     f"{DENSITY_TEXT[s['density']]}")
    return "\n".join(lines)
