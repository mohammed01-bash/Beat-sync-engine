"""Clip discovery, segment slicing, normalization, concatenation and audio muxing."""

from __future__ import annotations

import hashlib
import json
import os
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


# Proxy cache: each source clip is transcoded once at the output size/fps.
DEFAULT_CACHE_DIR = ".cache/proxies"
PROXY_CRF = 16  # near-transparent intermediate; segments are re-encoded at crf 20
PROXY_PREVIEW_CRF = 23
PROXY_PRESET = "veryfast"


def _source_stamp(path: Path) -> dict:
    st = path.stat()
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def proxy_path(clip: Path, cache_dir: Path, width: int, height: int, fps: int, preview: bool) -> Path:
    """Cache location of ``clip``'s proxy for one output format (stable across runs)."""
    tag = "preview" if preview else "full"
    key = f"{clip.resolve()}|{width}x{height}|{fps}|{tag}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return cache_dir / f"{clip.stem}_{width}x{height}_{fps}fps_{tag}_{digest}.mp4"


def ensure_proxy(
    clip: Path, cache_dir: Path, width: int, height: int, fps: int, preview: bool = False,
) -> tuple[Path, bool]:
    """Return ``(proxy, created)``: ``clip`` transcoded to ``width x height`` at ``fps``.

    The proxy is reused while the source file's size and mtime match the
    stamp stored next to it (``<proxy>.json``); otherwise it is re-encoded in
    place. Proxies are video-only, ``yuv420p`` with a one-second GOP so
    segment seeks stay fast and frame-accurate.
    """
    clip = Path(clip)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    proxy = proxy_path(clip, cache_dir, width, height, fps, preview)
    stamp_file = proxy.with_suffix(".json")
    stamp = _source_stamp(clip)
    if proxy.is_file() and stamp_file.is_file():
        try:
            if json.loads(stamp_file.read_text(encoding="utf-8")) == stamp:
                return proxy, False
        except (ValueError, OSError):
            pass

    partial = proxy.with_name(proxy.stem + ".partial.mp4")
    _run([
        "ffmpeg", "-y", "-v", "error", "-i", str(clip),
        "-an", "-sn", "-dn",
        "-vf", _video_filter(width, height, fps),
        "-c:v", "libx264",
        "-preset", PREVIEW_PRESET if preview else PROXY_PRESET,
        "-crf", str(PROXY_PREVIEW_CRF if preview else PROXY_CRF),
        "-g", str(fps), "-pix_fmt", "yuv420p", "-r", str(fps),
        "-flags:v", "+bitexact", *_NO_METADATA_ARGS,
        str(partial),
    ])
    os.replace(partial, proxy)
    stamp_file.write_text(json.dumps(stamp), encoding="utf-8")
    return proxy, True


# Tolerance for float comparisons between clip time and segment time.
_EPS = 1e-6


def cut_frames(cut_points: list[float], fps: int) -> list[int]:
    """Absolute frame index of every cut: ``round(t * fps)``.

    Each segment's length is ``next_cut_frame - cut_frame``, so every cut is
    within half a frame of its time and rounding never accumulates (no drift
    however many cuts). ``marker_export`` uses the same quantization.
    """
    return [round(t * fps) for t in cut_points]


@dataclass(frozen=True)
class SegmentPlan:
    """One rendered segment: which clip, where in it to start, and for how long."""

    index: int
    clip: Path
    start: float
    frames: int
    loop: bool


DEFAULT_MIN_CLIP_REMAIN = 0.3  # continuity: skip clips with less than this left (seconds)


def plan_segments(
    frame_marks: list[int],
    clips: list[Path],
    durations: dict[Path, float],
    fps: int,
    shuffle: bool = False,
    rng: random.Random | None = None,
    restart_clips: bool = False,
    min_clip_remain: float = DEFAULT_MIN_CLIP_REMAIN,
) -> list[SegmentPlan]:
    """Assign clips and in-clip start offsets to each beat interval.

    Clips come from a playlist (shuffled when ``shuffle`` is true, re-shuffled
    each time the playlist wraps). Every clip keeps its own playback cursor
    (starting at ``0.0``), so returning to a clip continues where it stopped.

    Continuity (default): for a slot of ``d`` seconds, walk the playlist from
    the next position and take the first clip whose remaining part
    ``duration - cursor`` is ``>= d`` and ``>= min_clip_remain``; slice
    ``[cursor, cursor + d]`` and advance its cursor. Clips that can't serve
    the slot are skipped (the walk continues after the chosen clip next
    time). When no clip has enough left, every clip is used up: the cursors
    wrap to ``0.0`` and the walk is repeated (the clip that just played keeps
    its cursor, see below). If even a full clip can't cover
    ``d``, the clip at the playlist position is looped from ``0.0`` (cursors
    untouched). With more than one clip, the clip that just played is never
    picked for the next slot (continuing it would hide the cut): when all
    other clips are used up they wrap to ``0.0`` while it keeps its cursor;
    it is reused only if no other clip is long enough even from the start; after a reshuffle, the new
    playlist never starts with it.

    ``restart_clips=True`` is the previous behavior: strict round-robin; a
    clip whose rest is too short restarts from ``0.0`` (cursor set to ``d``)
    and clips shorter than ``d`` are looped. ``min_clip_remain`` is unused.
    """
    if not clips:
        raise ValueError("clips must not be empty")
    if not (min_clip_remain >= 0 and min_clip_remain != float("inf")):
        raise ValueError("min_clip_remain must be a finite number >= 0")
    rng = rng or random.Random()
    order = list(clips)
    if shuffle:
        rng.shuffle(order)
    cursors = {clip: 0.0 for clip in clips}
    n = len(order)

    plans: list[SegmentPlan] = []
    if restart_clips:
        for index, (start_frame, end_frame) in enumerate(zip(frame_marks[:-1], frame_marks[1:])):
            frames = end_frame - start_frame
            if frames <= 0:
                continue
            if index > 0 and index % n == 0 and shuffle:
                rng.shuffle(order)
            clip = order[index % n]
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

    def fits(clip: Path, cursor: float, need: float) -> bool:
        left = durations[clip] - cursor
        return left >= need - _EPS and left >= min_clip_remain - _EPS

    def find(pos: int, need: float, from_start: bool, exclude: Path | None) -> int | None:
        for step in range(n):
            slot = (pos + step) % n
            clip = order[slot]
            if clip != exclude and fits(clip, 0.0 if from_start else cursors[clip], need):
                return slot
        return None

    def wrap_around(keep: Path | None) -> None:
        for clip in cursors:
            if clip != keep:
                cursors[clip] = 0.0

    pos = 0
    last: Path | None = None
    for index, (start_frame, end_frame) in enumerate(zip(frame_marks[:-1], frame_marks[1:])):
        frames = end_frame - start_frame
        if frames <= 0:
            continue
        seg_duration = frames / fps
        # The clip that just played is avoided: continuing it would hide the cut.
        avoid = last if n > 1 else None
        slot = find(pos, seg_duration, False, avoid)
        if slot is None and find(pos, seg_duration, True, avoid) is not None:
            wrap_around(keep=avoid)  # every other clip is used up
            slot = find(pos, seg_duration, False, avoid)
        if slot is None and avoid is not None:  # only the previous clip can serve the slot
            slot = find(pos, seg_duration, False, None)
            if slot is None and find(pos, seg_duration, True, None) is not None:
                wrap_around(keep=None)
                slot = find(pos, seg_duration, False, None)

        if slot is None:  # no clip is long enough even from the start: loop one
            slot = pos
            clip = order[slot]
            start, loop = 0.0, True
        else:
            clip = order[slot]
            start, loop = cursors[clip], False
            cursors[clip] = start + seg_duration
        plans.append(SegmentPlan(index, clip, start, frames, loop))
        last = clip

        pos = slot + 1
        if pos >= n:
            pos = 0
            if shuffle:
                rng.shuffle(order)
                if n > 1 and order[0] == last:  # no back-to-back repeat across a reshuffle
                    order[0], order[-1] = order[-1], order[0]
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
    cache_dir: str | Path | None = None,
    restart_clips: bool = False,
    min_clip_remain: float = DEFAULT_MIN_CLIP_REMAIN,
) -> str:
    """Assemble a beat-synced video.

    One segment is rendered per interval between consecutive ``cut_points``.
    Segment lengths are quantized to whole frames from absolute cut times so
    drift never accumulates. Each clip is played sequentially through a
    per-clip cursor that continues across visits (``restart_clips`` and
    ``min_clip_remain``: see ``plan_segments``).
    The playlist order is shuffled when ``shuffle`` is set or a ``seed`` is
    given. ``preview`` renders at 480p (short side) with the x264
    ``ultrafast`` preset. MP3/AAC audio is muxed unchanged (no re-encode);
    other formats are encoded to AAC 192k.

    With ``cache_dir`` each clip is first transcoded once to a proxy at the
    output size and fps (see ``ensure_proxy``) and segments are cut from the
    proxies; ``None`` cuts straight from the sources.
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
    sources = {clip: clip for clip in clips}
    if cache_dir is not None:
        for clip in tqdm(clips, desc="Preparing proxies", unit="clip"):
            sources[clip], _ = ensure_proxy(clip, Path(cache_dir), width, height, fps, preview)
    durations = {clip: probe_duration(sources[clip]) for clip in clips}
    rng = random.Random(seed)

    frame_marks = cut_frames(cut_points, fps)
    plans = plan_segments(
        frame_marks, clips, durations, fps,
        shuffle=shuffle or seed is not None, rng=rng,
        restart_clips=restart_clips, min_clip_remain=min_clip_remain,
    )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="beatsync_") as tmp:
        tmp_dir = Path(tmp)
        segment_paths: list[Path] = []

        for plan in tqdm(plans, desc="Rendering segments", unit="seg"):
            seg_path = tmp_dir / f"seg_{plan.index:05d}.mp4"
            _render_segment(sources[plan.clip], plan.start, plan.frames, plan.loop, seg_path, width, height, fps, preset)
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
