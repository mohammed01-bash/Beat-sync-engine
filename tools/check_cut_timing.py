"""Compare intended cut times with the cuts actually visible in a rendered video.

Intended cuts are the ``Kept = yes`` rows of a ``--debug`` table (times are
already shifted by ``--beat-offset``), read from a saved log, or a marker
``markers.json`` from ``--export-markers``. Actual cuts are found frame by
frame: every frame is decoded as small grayscale, and a cut is a frame whose
mean absolute difference from the previous frame is a clear outlier. Each
frame's time is its real presentation timestamp (``showinfo``), so container
offsets and frame drops show up as errors instead of being assumed away.

Usage:
    .venv/bin/python tools/check_cut_timing.py VIDEO --debug-log run.txt
    .venv/bin/python tools/check_cut_timing.py VIDEO --markers out/markers.json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

W, H = 64, 36  # analysis size; enough to see a shot change
ROW = re.compile(r"^\s*(-?\d+\.\d+)\s*\|.*\|\s*(yes|no)\b")


def intended_from_debug(text: str) -> list[float]:
    """Kept rows of a ``format_debug_table`` table (first table only)."""
    out = []
    for line in text.splitlines():
        m = ROW.match(line)
        if m and m.group(2) == "yes":
            out.append(float(m.group(1)))
    return out


def intended_from_markers(path: str) -> list[float]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("markers", data) if isinstance(data, dict) else data
    return [float(m["time_s"]) for m in items if m.get("type") == "cut"]


def probe(video: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=index,codec_type,codec_name,r_frame_rate,avg_frame_rate,start_time,time_base,nb_frames"
         ":format=start_time,duration", "-of", "json", video],
        capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def frame_times_and_luma(video: str) -> tuple[np.ndarray, np.ndarray]:
    """Decode every frame (no fps conversion) as WxH gray; return (pts_seconds, frames)."""
    cmd = ["ffmpeg", "-v", "info", "-nostats", "-i", video, "-map", "0:v:0",
           "-vf", f"scale={W}:{H}:flags=area,format=gray,showinfo",
           "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    frames = np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, H, W).astype(np.float32)
    times = [float(m) for m in re.findall(rb"pts_time:\s*(-?[\d.]+)", proc.stderr)]
    if len(times) != len(frames):
        raise RuntimeError(f"showinfo reported {len(times)} frames, decoded {len(frames)}")
    return np.array(times), frames


def detect_cuts(times: np.ndarray, frames: np.ndarray, ratio: float = 6.0, floor: float = 12.0) -> list[float]:
    """Times of frames that start a new shot.

    ``d[i]`` = mean |frame[i] - frame[i-1]|. Frame ``i`` is a cut when ``d[i]``
    is ``>= floor`` and ``>= ratio`` times the median of its neighbors
    (+/-4 frames, excluding itself), and the largest of its +/-1 frame
    neighbors (so cuts only a few frames apart are all found).
    """
    d = np.zeros(len(frames))
    d[1:] = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    cuts = []
    for i in range(1, len(d)):
        lo, hi = max(1, i - 4), min(len(d), i + 5)
        neigh = np.concatenate([d[lo:i], d[i + 1:hi]])
        base = float(np.median(neigh)) if neigh.size else 0.0
        if d[i] >= floor and d[i] >= ratio * max(base, 0.5) and d[i] == d[max(1, i - 1):i + 2].max():
            cuts.append(float(times[i]))
    return cuts


def compare(intended: list[float], actual: list[float], fps: float, window: float = 0.25) -> list[dict]:
    """Match each intended cut to the nearest unused actual cut within ``window`` seconds."""
    rows, used = [], set()
    act = np.array(actual)
    first_err = None
    for t in intended:
        row = {"intended": t, "actual": None, "err_ms": None, "err_frames": None, "drift_ms": None}
        if act.size:
            order = np.argsort(np.abs(act - t))
            for j in order:
                if abs(act[j] - t) > window:
                    break
                if j not in used:
                    used.add(int(j))
                    err = act[j] - t
                    first_err = err if first_err is None else first_err
                    row.update(actual=float(act[j]), err_ms=err * 1000, err_frames=err * fps,
                               drift_ms=(err - first_err) * 1000)
                    break
        rows.append(row)
    extra = [float(a) for j, a in enumerate(actual) if j not in used]
    return rows, extra


def report(rows: list[dict], extra: list[float], fps: float) -> str:
    lines = [f"{'#':>3} | {'Intended':>9} | {'Actual':>9} | {'Err(ms)':>8} | {'Err(fr)':>7} | {'Drift(ms)':>9}",
             "-" * 60]
    for i, r in enumerate(rows, 1):
        if r["actual"] is None:
            lines.append(f"{i:3d} | {r['intended']:9.3f} | {'missing':>9} | {'':>8} | {'':>7} | {'':>9}")
        else:
            lines.append(f"{i:3d} | {r['intended']:9.3f} | {r['actual']:9.3f} | {r['err_ms']:8.1f} | "
                         f"{r['err_frames']:7.2f} | {r['drift_ms']:9.1f}")
    found = [r for r in rows if r["actual"] is not None]
    if found:
        err = np.array([r["err_frames"] for r in found])
        t = np.array([r["intended"] for r in found])
        slope = np.polyfit(t, err * 1000 / fps, 1)[0] if len(found) > 2 else 0.0
        lines += ["",
                  f"matched {len(found)}/{len(rows)}, unexpected cuts {len(extra)}"
                  + (f" at {', '.join(f'{x:.3f}' for x in extra)}" if extra else ""),
                  f"error frames: mean {err.mean():+.2f}, min {err.min():+.2f}, max {err.max():+.2f}, "
                  f"|err| <= 0.5 frame: {(np.abs(err) <= 0.5 + 1e-6).sum()}/{len(err)}, "
                  f"<= 1 frame: {(np.abs(err) <= 1 + 1e-6).sum()}/{len(err)}",
                  f"drift (linear fit of error vs time): {slope:+.2f} ms per second"]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--debug-log", help="saved stdout of a --debug run")
    src.add_argument("--markers", help="markers.json from --export-markers")
    ap.add_argument("--window", type=float, default=0.25, help="max match distance in seconds")
    args = ap.parse_args(argv)

    intended = (intended_from_debug(Path(args.debug_log).read_text(encoding="utf-8"))
                if args.debug_log else intended_from_markers(args.markers))
    info = probe(args.video)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    num, den = map(int, v["avg_frame_rate"].split("/"))
    fps = num / den
    print("Streams:")
    for s in info["streams"]:
        print(f"  #{s['index']} {s['codec_type']:5} {s['codec_name']:6} start_time={s.get('start_time')} "
              f"r_frame_rate={s.get('r_frame_rate')} avg_frame_rate={s.get('avg_frame_rate')} "
              f"nb_frames={s.get('nb_frames')}")
    times, frames = frame_times_and_luma(args.video)
    steps = np.diff(times)
    print(f"Video: {len(times)} frames, first pts {times[0]:.6f} s, frame step min {steps.min()*1000:.3f} "
          f"max {steps.max()*1000:.3f} ms (1/fps = {1000/fps:.3f} ms)\n")
    actual = detect_cuts(times, frames)
    rows, extra = compare(intended, actual, fps, args.window)
    print(report(rows, extra, fps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
