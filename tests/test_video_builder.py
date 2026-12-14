import random
from pathlib import Path

import pytest

from src.video_builder import plan_segments

FPS = 30
A, B, C = Path("a.mp4"), Path("b.mp4"), Path("c.mp4")


def _marks(seconds):
    """Frame marks for consecutive segments of the given lengths (seconds)."""
    marks = [0]
    for s in seconds:
        marks.append(marks[-1] + round(s * FPS))
    return marks


def test_single_clip_plays_sequentially_then_restarts():
    plans = plan_segments(_marks([1, 1, 1, 1.5]), [A], {A: 3.5}, FPS, restart_clips=True)
    assert [p.start for p in plans] == pytest.approx([0.0, 1.0, 2.0, 0.0])
    assert not any(p.loop for p in plans)


def test_cursor_is_kept_per_clip_across_round_robin():
    plans = plan_segments(_marks([1, 2, 1, 2, 1, 2]), [A, B], {A: 10.0, B: 10.0}, FPS, restart_clips=True)
    assert [p.clip for p in plans] == [A, B] * 3
    assert [p.start for p in plans if p.clip == A] == pytest.approx([0.0, 1.0, 2.0])
    assert [p.start for p in plans if p.clip == B] == pytest.approx([0.0, 2.0, 4.0])


def test_exact_fit_uses_remaining_tail():
    plans = plan_segments(_marks([1, 1, 1]), [A], {A: 2.0}, FPS, restart_clips=True)
    assert [p.start for p in plans] == pytest.approx([0.0, 1.0, 0.0])


def test_restart_sets_cursor_to_segment_length():
    plans = plan_segments(_marks([1.5, 1.0, 1.0]), [A], {A: 2.0}, FPS, restart_clips=True)
    # 1.5 -> cursor 1.5; 1.0 doesn't fit in the 0.5 left -> restart, cursor 1.0; next starts at 1.0
    assert [p.start for p in plans] == pytest.approx([0.0, 0.0, 1.0])


def test_short_clip_loops():
    plans = plan_segments(_marks([2.0, 0.5, 2.0]), [A], {A: 1.0}, FPS, restart_clips=True)
    assert [(p.start, p.loop) for p in plans] == [(0.0, True), (0.0, False), (0.0, True)]


def test_zero_length_intervals_are_skipped():
    plans = plan_segments([0, 30, 30, 60], [A], {A: 10.0}, FPS, restart_clips=True)
    assert [p.index for p in plans] == [0, 2]
    assert [p.start for p in plans] == pytest.approx([0.0, 1.0])


def test_shuffle_reorders_playlist_but_keeps_sequential_cursors():
    clips = [A, B, C]
    durations = {c: 100.0 for c in clips}
    marks = _marks([1.0] * 30)
    plans = plan_segments(marks, clips, durations, FPS, restart_clips=True, shuffle=True, rng=random.Random(3))
    again = plan_segments(marks, clips, durations, FPS, restart_clips=True, shuffle=True, rng=random.Random(3))
    assert plans == again  # seeded -> reproducible
    orders = {tuple(p.clip for p in plans[i:i + 3]) for i in range(0, 30, 3)}
    assert len(orders) > 1  # playlist order actually shuffled
    for clip in clips:
        starts = [p.start for p in plans if p.clip == clip]
        assert starts == pytest.approx([float(i) for i in range(len(starts))])


def test_unshuffled_order_is_sorted_input_order():
    plans = plan_segments(_marks([1.0] * 6), [A, B, C], {A: 5, B: 5, C: 5}, FPS, restart_clips=True)
    assert [p.clip for p in plans] == [A, B, C, A, B, C]


def test_preview_size_keeps_aspect_with_480_short_side():
    from src.video_builder import preview_size

    assert preview_size(1920, 1080) == (854, 480)
    assert preview_size(1080, 1920) == (480, 854)


def test_audio_codec_args_copy_mp3_and_aac_only():
    from src.video_builder import audio_codec_args

    assert audio_codec_args("mp3") == ["-c:a", "copy"]
    assert audio_codec_args("aac") == ["-c:a", "copy"]
    for codec in ("pcm_s16le", "flac", None):
        assert audio_codec_args(codec)[:2] == ["-c:a", "aac"]


def _ffmpeg_ok():
    import shutil
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _decode(path):
    import subprocess

    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg not installed")
@pytest.mark.parametrize("ext", ["mp3", "wav"])
def test_build_video_preserves_audio_level_and_renders_preview(tmp_path, ext):
    import subprocess

    import numpy as np

    from src.video_builder import build_video

    clips = tmp_path / "clips"
    clips.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=2",
                    str(clips / "c.mp4")], check=True)
    audio = tmp_path / f"a.{ext}"
    # hot, limited master: square-ish 110 Hz wave at full scale
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=110:duration=2",
                    "-af", "volume=12dB,alimiter=limit=1:level=false", "-ac", "2", str(audio)], check=True)
    out = build_video([0.0, 1.0, 2.0], str(clips), str(audio), str(tmp_path / "o.mp4"), preview=True)

    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height", "-of", "csv=p=0", out], capture_output=True, text=True).stdout
    assert size.strip() == "854,480"
    src, dst = _decode(audio), _decode(out)
    n = min(src.size, dst.size) - 4096
    rms = lambda x: 20 * np.log10(np.sqrt(np.mean(x[:n] ** 2)))
    assert abs(rms(src) - rms(dst)) < 0.1
    if ext == "mp3":  # stream copy: bit-identical decoded audio
        assert np.array_equal(src[:n], dst[:n])
