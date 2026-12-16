"""Compare a candidate cut configuration with a ground-truth one, cut by cut.

Both configurations are run through the real pipeline (``main.run_analysis``,
no rendering). Each kept cut is compared at its *hit time*: the final cut
time with ``--lead-frames`` and ``--beat-offset`` removed (snapping stays,
it is part of where the cut lands). Cuts are matched one to one within
``--window`` ms (closest first).

Every row is described from the audio itself, so both sides use the same
measurements regardless of their own settings:

* ``Pos``: position on the Beat This! grid in 16ths: ``DB`` (downbeat),
  ``B`` (beat), ``+1``/``+2``/``+3`` (16th after the beat; ``+2`` = 8th note).
* ``Sec``: section label (``--density auto`` section detection).
* ``Hit``: drum types of the drums-stem onsets within +/-40 ms (``src.drum_hits``).
* ``Kick/Snr/Hat``: kick (30-150 Hz), snare (150 Hz-2 kHz) and hat (>6 kHz)
  band level of the nearest drums-stem onset within ``--window``, dB relative
  to the song's loud hits (0 = as loud as the song's 90th percentile).
* ``DrOn``: normalized full-drum onset strength of that onset.
* ``Mix``: full-mix peak level within +/-30 ms (dBFS).
* ``Loc``: ``DrOn`` divided by the strongest other drum onset within
  +/- half a beat (> 1: the strongest hit around).

MISSED rows also show why the candidate rejected its nearest candidate grid
point (``Cand``). Usage::

    .venv/bin/python tools/compare_cuts.py \\
        --truth "--preset presets/why20sec_perfect.yaml --audio input/Why20sec.mp3" \\
        --candidate "--audio input/Why20sec.mp3 --auto --hits kick,snare --subdivide 4"
"""

from __future__ import annotations

import argparse
import contextlib
import io
import shlex
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

POS_NAMES = ("B", "+1", "+2", "+3")


def run(argv: list[str]) -> tuple[dict, float]:
    """``(analysis, beat_offset)`` for a CLI argument list (dry run, debug on, output silenced)."""
    import main as cli

    args = cli.parse_args(list(argv) + ["--dry-run", "--debug"])
    with contextlib.redirect_stdout(io.StringIO()):
        analysis = cli.run_analysis(args, log=lambda *a: None)
    offset = args.beat_offset
    if analysis.get("auto"):
        offset = analysis["auto"].values().get("beat_offset", offset)
    return analysis, float(offset)


def kept_hits(analysis: dict, beat_offset: float) -> list[dict]:
    """Kept cuts with ``hit`` (final time minus lead and offset) and ``grid`` (hit minus snap)."""
    fps = float(analysis.get("fps") or 30.0)
    out = []
    for r in analysis["debug"]:
        if not r["kept"]:
            continue
        hit = r["time"] + (r.get("lead") or 0) / fps - beat_offset
        out.append({"final": r["time"], "hit": hit, "grid": hit - (r.get("snap_ms") or 0.0) / 1000.0, "row": r})
    return out


def match(truth: list[float], cand: list[float], window: float) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """One-to-one matching, closest pairs first. Returns ``(pairs, extra, missed)`` as indices."""
    pairs = sorted((abs(t - c), i, j) for i, t in enumerate(truth) for j, c in enumerate(cand)
                   if abs(t - c) <= window + 1e-9)
    ti, cj, out = set(), set(), []
    for _, i, j in pairs:
        if i not in ti and j not in cj:
            ti.add(i), cj.add(j), out.append((i, j))
    return sorted(out), [j for j in range(len(cand)) if j not in cj], [i for i in range(len(truth)) if i not in ti]


def prf(n_match: int, n_cand: int, n_truth: int) -> dict:
    p = n_match / n_cand if n_cand else 0.0
    r = n_match / n_truth if n_truth else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


class Features:
    """Audio measurements shared by both sides."""

    def __init__(self, audio: str, analysis: dict, window: float):
        import librosa

        from src import audio_analyzer as aa
        from src import drum_hits as dh
        from src.ai.stems import separate

        self.window = window
        y_dr, sr = librosa.load(str(separate(audio)["drums"]), sr=None, mono=True)
        self.hits = dh.classify(y_dr, sr)
        self.dh = dh
        self.y_mix, self.sr_mix = librosa.load(audio, sr=None, mono=True)
        self.aa = aa
        self.beats = np.asarray(analysis.get("beats") or [], float)
        self.downbeats = np.asarray(analysis.get("downbeats") or [], float)
        self.period = float(np.median(np.diff(self.beats))) if self.beats.size > 1 else 0.5
        self.sections = analysis.get("density") or []
        if not self.sections:
            from src.adaptive import density_sections

            self.sections, _ = density_sections(audio, beats=list(self.beats), downbeats=list(self.downbeats))

    def position(self, t: float) -> str:
        if self.beats.size == 0:
            return "?"
        i = int(np.searchsorted(self.beats, t + 1e-9) - 1)
        if i < 0:
            return "B" if abs(self.beats[0] - t) < self.period / 8 else "pre"
        span = self.beats[i + 1] - self.beats[i] if i + 1 < self.beats.size else self.period
        k = int(round((t - self.beats[i]) / span * 4))
        if k == 4:
            i, k = i + 1, 0
        if k == 0:
            b = self.beats[min(i, self.beats.size - 1)]
            return "DB" if self.downbeats.size and np.min(np.abs(self.downbeats - b)) < 0.07 else "B"
        return POS_NAMES[k]

    def section(self, t: float) -> str:
        for s in self.sections:
            if s["start"] <= t < s["end"]:
                return str(s.get("label", ""))[:6]
        return ""

    def describe(self, t: float) -> dict:
        h, times = self.hits, self.hits["times"]
        near40 = np.flatnonzero(np.abs(times - t) <= 0.04 + 1e-9)
        label = self.dh.label(set().union(*[h["types"][i] for i in near40])) if near40.size else ""
        d = np.abs(times - t)
        row = {"pos": self.position(t), "sec": self.section(t), "hit": label,
               "mix": float(self.aa._peak_levels_db(self.y_mix, self.sr_mix, [t])[0]),
               "kick": None, "snare": None, "hat": None, "dron": None, "loc": None}
        if d.size and d.min() <= self.window + 1e-9:
            i = int(np.argmin(d))
            for k in ("kick", "snare", "hat"):
                row[k] = float(h["type_strength"][k][i])
            row["dron"] = float(h["strengths"][i])
            others = np.flatnonzero((np.abs(times - times[i]) <= self.period / 2) & (np.arange(times.size) != i))
            peak = float(h["strengths"][others].max()) if others.size else 0.0
            row["loc"] = row["dron"] / peak if peak > 0 else float("inf")
        return row


HEAD = (f"{'Time':>7} | {'Pos':>3} | {'Sec':<6} | {'Hit':<6} | {'Kick':>6} | {'Snr':>6} | {'Hat':>6} | "
        f"{'DrOn':>5} | {'Mix':>6} | {'Loc':>5}")


def fmt(t: float, f: dict, extra: str = "") -> str:
    def num(v, w=6, p=1):
        return f"{'':>{w}}" if v is None else (f"{'inf':>{w}}" if v == float("inf") else f"{v:{w}.{p}f}")

    return (f"{t:7.3f} | {f['pos']:>3} | {f['sec']:<6} | {f['hit']:<6} | {num(f['kick'])} | {num(f['snare'])} | "
            f"{num(f['hat'])} | {num(f['dron'], 5, 2)} | {num(f['mix'])} | {num(f['loc'], 5, 2)}" + extra)


def nearest_reason(analysis: dict, beat_offset: float, t: float, window: float) -> str:
    """Why the candidate did not cut near ``t``: reason of its closest grid point within the window."""
    rows = [r for r in analysis["debug"] if not r["kept"]]
    if not rows:
        return ""
    r = min(rows, key=lambda r: abs(r["time"] - beat_offset - t))
    d = (r["time"] - beat_offset - t) * 1000
    return f"{r['reason']} ({d:+.0f} ms)" if abs(d) <= window * 1000 + 1e-6 else "no grid point"


def compare(truth_argv: list[str], cand_argv: list[str], window_ms: float = 50.0) -> dict:
    """Run both sides and return matched/extra/missed rows with features and the scores."""
    truth_an, truth_off = run(truth_argv)
    cand_an, cand_off = run(cand_argv)
    audio = cand_argv[cand_argv.index("--audio") + 1]
    window = window_ms / 1000.0
    feats = Features(audio, cand_an, window)
    truth = kept_hits(truth_an, truth_off)
    cand = kept_hits(cand_an, cand_off)
    pairs, extra, missed = match([c["hit"] for c in truth], [c["hit"] for c in cand], window)
    out = {"truth": truth, "cand": cand, "scores": prf(len(pairs), len(cand), len(truth)),
           "matched": [], "extra": [], "missed": []}
    for i, j in pairs:
        t = cand[j]["hit"]
        out["matched"].append({"time": t, "truth": truth[i]["hit"], **feats.describe(t)})
    for j in extra:
        t = cand[j]["hit"]
        out["extra"].append({"time": t, **feats.describe(t)})
    for i in missed:
        t = truth[i]["hit"]
        out["missed"].append({"time": t, "cand": nearest_reason(cand_an, cand_off, t, window), **feats.describe(t)})
    return out


def report(res: dict) -> str:
    s = res["scores"]
    lines = [f"truth {len(res['truth'])} cuts, candidate {len(res['cand'])} cuts, matched {len(res['matched'])}: "
             f"precision {s['precision']:.3f}, recall {s['recall']:.3f}, F1 {s['f1']:.3f}"]
    for name, rows, extra in (("MATCHED", res["matched"], lambda r: f" | truth {r['truth']:.3f}"),
                              ("EXTRA (candidate only)", res["extra"], lambda r: ""),
                              ("MISSED (truth only)", res["missed"], lambda r: f" | cand: {r['cand']}")):
        lines += ["", f"{name}: {len(rows)}", HEAD + (" | Note" if name != "EXTRA (candidate only)" else ""),
                  "-" * (len(HEAD) + 7)]
        lines += [fmt(r["time"], r, extra(r)) for r in rows]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--truth", required=True, help="ground-truth CLI arguments (quoted)")
    ap.add_argument("--candidate", required=True, help="candidate CLI arguments (quoted)")
    ap.add_argument("--window", type=float, default=50.0, help="match window, ms (default 50)")
    a = ap.parse_args(argv)
    print(report(compare(shlex.split(a.truth), shlex.split(a.candidate), a.window)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
