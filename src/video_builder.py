"""Clip discovery, segment slicing, normalization, concatenation and audio muxing."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tqdm import tqdm

VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm")
SUPPORTED_RESOLUTIONS = ("1920x1080", "1080x1920")

# --preview: short side in pixels and x264 preset (full renders use "fast").
PREVIEW_SHORT_SIDE = 480
PREVIEW_PRESET = "ultrafast"
FULL_PRESET = "fast"

# Source audio codecs muxed into the MP4 as-is: re-encoding to AAC lowers the
# level of hot masters whose decoded peaks exceed 0 dBFS (~0.7 dB on some tracks).
COPY_AUDIO_CODECS = ("mp3", "aac")

# Strip container/stream metadata and encoder identification tags from outputs.
_NO_METADATA_ARGS = ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(cmd)}\n{result.stderr[-2000:]}")


def _require_tools() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Required tool not found on PATH: {tool}")


def discover_clips(clips_dir: str) -> list[Path]:
    """Return sorted video files in ``clips_dir`` with a supported extension."""
    directory = Path(clips_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"Clips directory not found: {clips_dir}")
    clips = sorted(
        p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    if not clips:
        raise FileNotFoundError(f"No video clips ({', '.join(VIDEO_EXTENSIONS)}) found in {clips_dir}")
    return clips


def probe_duration(path: str | Path) -> float:
    """Return a media file's duration in seconds using ffprobe."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "json", str(path),
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {result.stderr.strip()}")
    try:
        return float(json.loads(result.stdout)["format"]["duration"])
    except (KeyError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Could not read duration of {path}") from exc


def probe_audio_codec(path: str | Path) -> str | None:
    """Return the codec name of the first audio stream (``None`` if unknown)."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    codec = result.stdout.strip().splitlines()
    return codec[0].strip() if result.returncode == 0 and codec else None


def audio_codec_args(codec: str | None) -> list[str]:
    """Copy MP3/AAC audio unchanged; encode anything else to AAC 192k."""
    if codec in COPY_AUDIO_CODECS:
        return ["-c:a", "copy"]
    return ["-c:a", "aac", "-b:a", "192k", "-flags:a", "+bitexact"]


def parse_resolution(resolution: str) -> tuple[int, int]:
    if resolution not in SUPPORTED_RESOLUTIONS:
        raise ValueError(f"Unsupported resolution {resolution!r}; choose from {SUPPORTED_RESOLUTIONS}")
    width, height = resolution.split("x")
    return int(width), int(height)


def preview_size(width: int, height: int) -> tuple[int, int]:
    """Scale ``width x height`` so the short side is ``PREVIEW_SHORT_SIDE`` (even dimensions)."""
    scale = PREVIEW_SHORT_SIDE / min(width, height)
    return 2 * round(width * scale / 2), 2 * round(height * scale / 2)


def _video_filter(width: int, height: int, fps: int) -> str:
    # Scale to cover the target frame, center-crop, then normalize fps/pixel format.
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p"
    )


def _render_segment(
    clip: Path, start: float, frames: int, loop: bool, out_path: Path,
    width: int, height: int, fps: int, preset: str = FULL_PRESET,
) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if loop:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-ss", f"{start:.3f}", "-i", str(clip)]
    cmd += [
        "-an", "-sn", "-dn",
        "-vf", _video_filter(width, height, fps),
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", preset, "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-flags:v", "+bitexact",
        *_NO_METADATA_ARGS,
        str(out_path),
    ]
    _run(cmd)


# Tolerance for float comparisons between clip time and segment time.
_EPS = 1e-6


@dataclass(frozen=True)
class SegmentPlan:
    """One rendered segment: which clip, where in it to start, and for how long."""

    index: int
    clip: Path
    start: float
    frames: int
    loop: bool


def plan_segments(
    frame_marks: list[int],
    clips: list[Path],
    durations: dict[Path, float],
    fps: int,
    shuffle: bool = False,
    rng: random.Random | None = None,
) -> list[SegmentPlan]:
    """Assign clips and in-clip start offsets to each beat interval.

    Clips are used round-robin from a playlist (shuffled when ``shuffle`` is
    true, re-shuffled each time the playlist is exhausted). Every clip keeps
    its own playback cursor, so returning to a clip continues where it left
    off instead of jumping around:

    * if the rest of the clip covers the segment, slice ``[cursor, cursor + d]``
      and advance the cursor by ``d``;
    * else if the whole clip is at least ``d`` long, restart from ``0.0`` and
      set the cursor to ``d``;
    * otherwise the clip is shorter than ``d`` and is looped to fill it.
    """
    if not clips:
        raise ValueError("clips must not be empty")
    rng = rng or random.Random()
    order = list(clips)
    if shuffle:
        rng.shuffle(order)
    cursors = {clip: 0.0 for clip in clips}

    plans: list[SegmentPlan] = []
    for index, (start_frame, end_frame) in enumerate(zip(frame_marks[:-1], frame_marks[1:])):
        frames = end_frame - start_frame
        if frames <= 0:
            continue
        if index > 0 and index % len(order) == 0 and shuffle:
            rng.shuffle(order)
        clip = order[index % len(order)]
        seg_duration = frames / fps
        clip_duration = durations[clip]
        offset = cursors[clip]

        if clip_duration - offset >= seg_duration - _EPS:
            start, loop = offset, False
            cursors[clip] = offset + seg_duration
        elif clip_duration >= seg_duration - _EPS:
            start, loop = 0.0, False
            cursors[clip] = seg_duration
        else:
            start, loop = 0.0, True
            cursors[clip] = 0.0
        plans.append(SegmentPlan(index, clip, start, frames, loop))
    return plans


def build_video(
    cut_points: list[float],
    clips_dir: str,
    audio_path: str,
    output_path: str,
    resolution: str = "1920x1080",
    fps: int = 30,
    shuffle: bool = False,
    seed: int | None = None,
    preview: bool = False,
) -> str:
    """Assemble a beat-synced video.

    One segment is rendered per interval between consecutive ``cut_points``.
    Segment lengths are quantized to whole frames from absolute cut times so
    drift never accumulates. Clips are used round-robin and each clip is
    played sequentially through a per-clip cursor (see ``plan_segments``).
    The playlist order is shuffled when ``shuffle`` is set or a ``seed`` is
    given. ``preview`` renders at 480p (short side) with the x264
    ``ultrafast`` preset. MP3/AAC audio is muxed unchanged (no re-encode);
    other formats are encoded to AAC 192k.
    """
    _require_tools()
    if len(cut_points) < 2:
        raise ValueError("cut_points must contain at least a start and an end")
    if fps <= 0:
        raise ValueError("fps must be positive")
    width, height = parse_resolution(resolution)
    preset = FULL_PRESET
    if preview:
        width, height = preview_size(width, height)
        preset = PREVIEW_PRESET

    clips = discover_clips(clips_dir)
    durations = {clip: probe_duration(clip) for clip in clips}
    rng = random.Random(seed)

    frame_marks = [round(t * fps) for t in cut_points]
    plans = plan_segments(
        frame_marks, clips, durations, fps,
        shuffle=shuffle or seed is not None, rng=rng,
    )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="beatsync_") as tmp:
        tmp_dir = Path(tmp)
        segment_paths: list[Path] = []

        for plan in tqdm(plans, desc="Rendering segments", unit="seg"):
            seg_path = tmp_dir / f"seg_{plan.index:05d}.mp4"
            _render_segment(plan.clip, plan.start, plan.frames, plan.loop, seg_path, width, height, fps, preset)
            segment_paths.append(seg_path)

        if not segment_paths:
            raise RuntimeError("No segments were rendered")

        concat_list = tmp_dir / "concat.txt"
        concat_list.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in segment_paths), encoding="utf-8"
        )
        joined = tmp_dir / "joined.mp4"
        _run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy",
            "-bsf:v", "filter_units=remove_types=6",  # drop SEI units (encoder identification banner)
            *_NO_METADATA_ARGS, str(joined),
        ])

        _run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(joined), "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            *audio_codec_args(probe_audio_codec(audio_path)),
            "-shortest",
            "-movflags", "+faststart",
            *_NO_METADATA_ARGS,
            str(output),
        ])

    return str(output)
