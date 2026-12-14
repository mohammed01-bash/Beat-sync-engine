import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from src import video_builder as vb

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                                reason="ffmpeg not installed")


def _clip(path, size="320x240", rate=25, duration=1):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=size={size}:rate={rate}:duration={duration}", str(path)], check=True)
    return path


def _stream(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return out.strip()


@pytest.fixture
def ffmpeg_calls(monkeypatch):
    calls = []
    real = vb._run

    def spy(cmd):
        calls.append(cmd)
        real(cmd)

    monkeypatch.setattr(vb, "_run", spy)
    return calls


def test_proxy_matches_output_format(tmp_path):
    src = _clip(tmp_path / "c.mp4", rate=25)
    proxy, created = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    assert created and proxy.is_file() and proxy.parent == tmp_path / "cache"
    assert _stream(proxy) == "480,270,30/1"
    assert json.loads(proxy.with_suffix(".json").read_text())["size"] == src.stat().st_size
    assert not list((tmp_path / "cache").glob("*.partial.mp4"))


def test_proxy_reused_when_source_unchanged(tmp_path, ffmpeg_calls):
    src = _clip(tmp_path / "c.mp4")
    first, created1 = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    mtime = first.stat().st_mtime_ns
    second, created2 = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    assert created1 and not created2 and first == second
    assert len(ffmpeg_calls) == 1 and first.stat().st_mtime_ns == mtime


def test_proxy_rebuilt_when_mtime_changes(tmp_path, ffmpeg_calls):
    src = _clip(tmp_path / "c.mp4")
    vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    st = src.stat()
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    _, created = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    assert created and len(ffmpeg_calls) == 2


def test_proxy_rebuilt_when_size_changes(tmp_path):
    src = _clip(tmp_path / "c.mp4", duration=1)
    proxy, _ = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    st = src.stat()
    _clip(src, duration=2)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))  # same mtime, different size
    again, created = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    assert created and again == proxy
    assert vb.probe_duration(again) == pytest.approx(2.0, abs=0.1)


def test_proxy_rebuilt_when_stamp_missing_or_corrupt(tmp_path):
    src = _clip(tmp_path / "c.mp4")
    proxy, _ = vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)
    proxy.with_suffix(".json").write_text("{not json")
    assert vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)[1]
    proxy.with_suffix(".json").unlink()
    assert vb.ensure_proxy(src, tmp_path / "cache", 480, 270, 30)[1]


def test_proxy_path_depends_on_format_and_preview(tmp_path):
    clip = tmp_path / "c.mp4"
    cache = tmp_path / "cache"
    paths = {
        vb.proxy_path(clip, cache, 1920, 1080, 30, False),
        vb.proxy_path(clip, cache, 1080, 1920, 30, False),
        vb.proxy_path(clip, cache, 1920, 1080, 24, False),
        vb.proxy_path(clip, cache, 854, 480, 30, True),
    }
    assert len(paths) == 4
    assert vb.proxy_path(clip, cache, 1920, 1080, 30, False) == vb.proxy_path(clip, cache, 1920, 1080, 30, False)
    # same stem in another folder gets another proxy
    other = tmp_path / "x" / "c.mp4"
    assert vb.proxy_path(other, cache, 1920, 1080, 30, False) not in paths


def test_build_video_uses_proxies_and_reuses_them(tmp_path, ffmpeg_calls):
    clips = tmp_path / "clips"
    clips.mkdir()
    _clip(clips / "a.mp4", size="640x360", rate=50, duration=2)
    _clip(clips / "b.mp4", size="640x360", rate=50, duration=2)
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
                    str(audio)], check=True)
    cache = tmp_path / "cache"
    out = vb.build_video([0.0, 0.5, 1.0, 2.0], str(clips), str(audio), str(tmp_path / "o.mp4"),
                         preview=True, cache_dir=cache)
    assert _stream(out) == "854,480,30/1"
    proxies = sorted(cache.glob("*.mp4"))
    assert len(proxies) == 2 and all("854x480_30fps_preview" in p.name for p in proxies)
    seg_inputs = [c[c.index("-i") + 1] for c in ffmpeg_calls if "-frames:v" in c]
    assert seg_inputs and all(Path(p).parent == cache for p in seg_inputs)

    ffmpeg_calls.clear()
    vb.build_video([0.0, 1.0, 2.0], str(clips), str(audio), str(tmp_path / "o2.mp4"),
                   preview=True, cache_dir=cache)
    assert not [c for c in ffmpeg_calls if "-crf" in c and "-frames:v" not in c]  # no proxy re-encode


def test_build_video_without_cache_reads_sources(tmp_path, ffmpeg_calls):
    clips = tmp_path / "clips"
    clips.mkdir()
    _clip(clips / "a.mp4")
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
                    str(audio)], check=True)
    vb.build_video([0.0, 1.0], str(clips), str(audio), str(tmp_path / "o.mp4"), preview=True)
    seg_inputs = [c[c.index("-i") + 1] for c in ffmpeg_calls if "-frames:v" in c]
    assert seg_inputs == [str(clips / "a.mp4")]
    assert not (tmp_path / ".cache").exists()
