"""Score a --dry-run --debug log: drum-hit alignment, cuts per section, agreement with a reference.

Kept cuts come from the debug table exactly like ``tools/check_cut_timing.py``
(``intended_from_debug``); the ``Lead`` and ``Snap`` columns, when present,
give each cut's hit time (final time + lead) and grid time (hit time - snap).
Drum hits are peak-picked onsets of the Demucs drums stem (the same
``_onset_peaks`` --snap-to-onset uses).

Usage:
    .venv/bin/python main.py --audio SONG --auto --dry-run --debug > run.txt
    .venv/bin/python tools/adaptive_report.py SONG run.txt [--ref ref.txt --ref-offset -0.05]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.check_cut_timing import compare, intended_from_debug  # noqa: E402

SECTION_ROW = re.compile(r"^\s*(\d+\.\d+)\s*\|\s*(\d+\.\d+)\s*\|\s*(\S*)\s*\|\s*(-?\d+\.\d+)\s*\|\s*([+-]\d+\.\d+)\s*\|\s*(.+)$")


def parse_table(text: str) -> list[dict]:
    """Rows of the first debug table as ``{column: text}`` (column names from its header)."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip().startswith("Time |")), None)
    if start is None:
        return []
    cols = [c.strip() for c in lines[start].split("|")]
    rows = []
    for line in lines[start + 2:]:
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != len(cols) or not re.match(r"^-?\d+\.\d+$", parts[0]):
            break
        rows.append(dict(zip(cols, parts)))
    return rows


def kept_cuts(text: str, fps: float = 30.0) -> list[dict]:
    """Kept cuts: ``final`` (debug Time), ``hit`` (before the lead) and ``grid`` (before the snap)."""
    finals = intended_from_debug(text)
    rows = [r for r in parse_table(text) if r["Kept"].startswith("yes")]
    assert len(rows) == len(finals), "debug table and kept rows disagree"
    out = []
    for t, r in zip(finals, rows):
        lead = int(r.get("Lead") or 0) if r.get("Lead", "").lstrip("-").isdigit() else 0
        hit = t + abs(lead) / fps
        snap = float(r["Snap"]) / 1000.0 if r.get("Snap") else 0.0
        out.append({"final": t, "hit": hit, "grid": hit - snap, "sub": bool(r.get("Sub"))})
    return out


def sections(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = SECTION_ROW.match(line)
        if m:
            out.append({"start": float(m[1]), "end": float(m[2]), "label": m[3], "energy_db": float(m[4]),
                        "rel_db": float(m[5]), "density": m[6].strip()})
    return out


def drum_hits(audio: str) -> np.ndarray:
    import librosa

    from src.ai.stems import separate
    from src.audio_analyzer import _onset_peaks

    y, sr = librosa.load(str(separate(audio)["drums"]), sr=None, mono=True)
    return _onset_peaks(y, sr)[0]


def no_hit(times, hits: np.ndarray, window: float = 0.02) -> list[float]:
    """Times with no drum hit within ``+/-window`` seconds."""
    if hits.size == 0:
        return list(times)
    return [t for t in times if np.min(np.abs(hits - t)) > window + 1e-9]


def agreement(cand: list[float], ref: list[float], window: float = 0.03) -> dict:
    rows, _ = compare(sorted(ref), sorted(cand), fps=30.0, window=window)
    matched = sum(r["actual"] is not None for r in rows)
    p = matched / len(cand) if cand else 0.0
    r = matched / len(ref) if ref else 0.0
    return {"matched": matched, "precision": p, "recall": r, "f": 2 * p * r / (p + r) if p + r else 0.0}


def summarize(audio: str, text: str, ref_text: str | None = None, ref_offset: float = 0.0,
              fps: float = 30.0, hits: np.ndarray | None = None) -> dict:
    cuts = kept_cuts(text, fps)
    hits = drum_hits(audio) if hits is None else hits
    secs = sections(text)
    out = {"cuts": len(cuts), "no_hit": no_hit([c["hit"] for c in cuts], hits),
           "per_section": [(s, sum(s["start"] <= c["grid"] < s["end"] or
                                   (s is secs[-1] and c["grid"] == s["end"]) for c in cuts)) for s in secs],
           "subs": sum(c["sub"] for c in cuts)}
    if ref_text is not None:
        ref = [t - ref_offset for t in intended_from_debug(ref_text)]  # reference grid/hit times
        ref_final = intended_from_debug(ref_text)
        out["ref_cuts"] = len(ref)
        out["vs_ref_grid"] = agreement([c["grid"] for c in cuts], ref)
        out["vs_ref_final"] = agreement([c["final"] for c in cuts], ref_final)
        out["ref_no_hit"] = no_hit(ref, hits)
    return out


def format_summary(name: str, s: dict) -> str:
    lines = [f"{name}: {s['cuts']} cuts ({s['subs']} on sub points), "
             f"{len(s['no_hit'])} with no drum hit within +/-20 ms"
             + (f" ({', '.join(f'{t:.3f}' for t in s['no_hit'])})" if s["no_hit"] else "")]
    for sec, n in s["per_section"]:
        lines.append(f"  {sec['start']:6.2f}-{sec['end']:6.2f} {sec['label']:<7} {sec['rel_db']:+5.1f} dB "
                     f"{sec['density']:<28} {n} cuts")
    for key, label in (("vs_ref_grid", "selection (grid times)"), ("vs_ref_final", "final times")):
        if key in s:
            a = s[key]
            lines.append(f"  vs reference, {label}: {a['matched']} matched, precision {a['precision']:.2f}, "
                         f"recall {a['recall']:.2f}, F {a['f']:.2f}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio")
    ap.add_argument("log", help="saved --dry-run --debug stdout")
    ap.add_argument("--ref", help="reference --debug log (e.g. presets/why20sec_perfect.yaml run)")
    ap.add_argument("--ref-offset", type=float, default=0.0,
                    help="--beat-offset of the reference run, removed before matching grid times")
    ap.add_argument("--fps", type=float, default=30.0)
    a = ap.parse_args(argv)
    ref = Path(a.ref).read_text(encoding="utf-8") if a.ref else None
    s = summarize(a.audio, Path(a.log).read_text(encoding="utf-8"), ref, a.ref_offset, a.fps)
    print(format_summary(Path(a.audio).name, s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
