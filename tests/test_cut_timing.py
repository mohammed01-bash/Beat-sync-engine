"""Cut timing: absolute frame quantization (no drift) and the rendered cuts themselves."""

import importlib.util
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from src.video_builder import build_video, cut_frames, plan_segments

FPS_VALUES = (25, 30, 50)
ROOT = Path(__file__).resolve().parents[1]


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_cut_timing", ROOT / "tools" / "check_cut_timing.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_cut_timing"] = mod
    spec.loader.exec_module(mod)
    return mod


def _irregular_cuts(n, seed, lo=0.09, hi=0.41):
    """``n`` interior cuts with irregular, non-frame-aligned gaps (beat-like 8ths and quarters)."""
    rng = random.Random(seed)
    t, out = 0.0, [0.0]
    for _ in range(n):
        t += rng.uniform(lo, hi)
        out.append(round(t, 6))
    out.append(round(t + 0.5, 6))
    return out


# ---- frame quantization ---------------------------------------------------------------------------

@pytest.mark.parametrize("fps", FPS_VALUES)
def test_cut_frames_are_absolute_rounding(fps):
    cuts = _irregular_cuts(150, seed=fps)
    frames = cut_frames(cuts, fps)
    assert frames == [round(t * fps) for t in cuts]
    assert max(abs(f / fps - t) for f, t in zip(frames, cuts)) <= 0.5 / fps + 1e-9


@pytest.mark.parametrize("fps", FPS_VALUES)
def test_planned_segments_never_drift_over_many_cuts(fps):
    cuts = _irregular_cuts(150, seed=100 + fps)
    clips = [Path("a.mp4"), Path("b.mp4"), Path("c.mp4")]
    plans = plan_segments(cut_frames(cuts, fps), clips, {c: 1000.0 for c in clips}, fps)
    # Where each segment starts in the output = sum of the lengths before it.
    starts = np.concatenate([[0], np.cumsum([p.frames for p in plans])])
    expected = [f for f in cut_frames(cuts, fps)]
    expected = [f for i, f in enumerate(expected) if i == 0 or f != expected[i - 1]]
    assert starts.tolist() == expected
    err = starts / fps - np.array([t for i, t in enumerate(cuts) if i == 0 or
                                   round(t * fps) != round(cuts[i - 1] * fps)])
    assert np.abs(err).max() <= 0.5 / fps + 1e-9
    # No trend: the error over the last 50 cuts is no worse than over the first 50.
    assert abs(err[-50:].mean() - err[:50].mean()) < 0.25 / fps


@pytest.mark.parametrize("fps", FPS_VALUES)
def test_per_segment_rounding_would_drift(fps):
    """Guard: the naive scheme (round each length) drifts, so the tests above are meaningful."""
    cuts = _irregular_cuts(150, seed=7)
    naive = np.cumsum([0] + [round((b - a) * fps) for a, b in zip(cuts[:-1], cuts[1:])])
    worst = np.abs(naive / fps - np.array(cuts)).max()
    assert worst > 1.0 / fps  # more than a frame off somewhere
    assert np.abs(np.array(cut_frames(cuts, fps)) / fps - np.array(cuts)).max() <= 0.5 / fps + 1e-9


@pytest.mark.parametrize("fps", FPS_VALUES)
def test_zero_length_and_sub_frame_gaps(fps):
    cuts = [0.0, 0.001, 0.002, 1.0 / fps * 0.4, 1.0, 1.0, 2.0]
    frames = cut_frames(cuts, fps)
    plans = plan_segments(frames, [Path("a"), Path("b")], {Path("a"): 9.0, Path("b"): 9.0}, fps)
    assert sum(p.frames for p in plans) == round(2.0 * fps)
    assert all(p.frames > 0 for p in plans)


# ---- real render ----------------------------------------------------------------------------------

def _ffmpeg_ok():
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg not installed")
@pytest.mark.parametrize("fps", FPS_VALUES)
def test_rendered_cuts_land_on_their_frames_without_drift(tmp_path, fps):
    """Render 100+ cuts from flat-color clips and find every cut in the output frame by frame."""
    clips = tmp_path / "clips"
    clips.mkdir()
    # Flat clips with very different brightness; the clip that just played is never reused
    # for the next slot, so every cut changes the picture.
    for i, color in enumerate(("black", "white", "gray", "red")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"color=c={color}:size=64x36:rate={fps}:duration=20", "-pix_fmt", "yuv420p",
                        str(clips / f"c{i}.mp4")], check=True)
    cuts = _irregular_cuts(105, seed=fps, lo=0.1, hi=0.16)
    audio = tmp_path / "a.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={cuts[-1]}",
                    str(audio)], check=True)
    out = build_video(cuts, str(clips), str(audio), str(tmp_path / "o.mp4"), fps=fps, preview=True,
                      cache_dir=tmp_path / "cache")

    chk = _load_checker()
    times, frames = chk.frame_times_and_luma(out)
    assert times[0] == 0.0
    assert np.allclose(np.diff(times), 1.0 / fps, atol=1e-3)
    actual = chk.detect_cuts(times, frames)
    interior = cuts[1:-1]
    rows, extra = chk.compare(interior, actual, fps, window=0.5 / fps + 1e-3)
    assert not extra and all(r["actual"] is not None for r in rows)
    # Each cut is exactly on its absolute frame, i.e. within half a frame of the intended time.
    for r, t in zip(rows, interior):
        assert round(r["actual"] * fps) == round(t * fps)
        assert abs(r["err_frames"]) <= 0.5 + 1e-3
    # No accumulation: the fitted error trend over the whole span stays under a quarter frame
    # (rounding noise alone; any added/dropped frame would shift every later cut by a whole frame).
    slope = np.polyfit(interior, [r["err_frames"] for r in rows], 1)[0]
    assert abs(slope * (interior[-1] - interior[0])) < 0.25

    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time", "-of", "json", out],
        capture_output=True, text=True, check=True).stdout)
    assert {s["codec_type"]: float(s["start_time"]) for s in info["streams"]} == {"video": 0.0, "audio": 0.0}
