import shutil
import sys

import numpy as np
import pytest
import soundfile as sf

from src.ai import MissingDependencyError, available, require
from src.ai import stems as stems_mod
from src.audio_analyzer import analyze_beats
from tests.ai_fakes import SR, install_fake_demucs, tone


def test_require_reports_install_hint(monkeypatch):
    monkeypatch.setitem(sys.modules, "demucs_fake_missing", None)
    with pytest.raises(MissingDependencyError) as err:
        require("demucs_fake_missing", "--stems", "demucs")
    msg = str(err.value)
    assert "--stems" in msg and "demucs" in msg and "requirements-ai.txt" in msg
    assert isinstance(err.value, RuntimeError)
    assert not available("demucs_fake_missing") and available("json")


def test_file_hash_is_content_based(tmp_path):
    a = tone(tmp_path / "a.wav")
    b = tmp_path / "copy.wav"
    shutil.copy(a, b)
    assert stems_mod.file_hash(a) == stems_mod.file_hash(b)
    assert len(stems_mod.file_hash(a)) == 64
    tone(b, freq=330.0)
    assert stems_mod.file_hash(a) != stems_mod.file_hash(b)


def test_separate_writes_and_caches_stems(tmp_path, monkeypatch):
    calls = install_fake_demucs(monkeypatch)
    song = tone(tmp_path / "song.wav")
    cache = tmp_path / "stems"
    paths = stems_mod.separate(song, cache)
    assert set(paths) == {"drums", "bass", "other", "vocals"}
    assert all(p.is_file() and p.parent.parent == cache for p in paths.values())
    assert paths["drums"].parent.name.endswith("_htdemucs")
    again = stems_mod.separate(song, cache)
    assert again == paths and len(calls) == 1  # cache hit


def test_cache_keyed_by_hash_not_name(tmp_path, monkeypatch):
    calls = install_fake_demucs(monkeypatch)
    song = tone(tmp_path / "song.wav")
    cache = tmp_path / "stems"
    first = stems_mod.separate(song, cache)
    moved = tmp_path / "other_name.wav"
    shutil.copy(song, moved)
    assert stems_mod.separate(moved, cache) == first and len(calls) == 1
    tone(moved, freq=440.0)  # edited content -> separated again
    assert stems_mod.separate(moved, cache)["drums"] != first["drums"] and len(calls) == 2


def test_incomplete_separation_is_not_cached(tmp_path, monkeypatch):
    def partial(audio_path, out_dir, model_name):
        sf.write(str(out_dir / "drums.wav"), np.zeros(100), SR)

    install_fake_demucs(monkeypatch, partial)
    song = tone(tmp_path / "song.wav")
    with pytest.raises(RuntimeError, match="bass"):
        stems_mod.separate(song, tmp_path / "stems")
    assert list((tmp_path / "stems").iterdir()) == []  # temp folder cleaned up


def test_crashing_separation_leaves_no_cache(tmp_path, monkeypatch):
    def boom(audio_path, out_dir, model_name):
        (out_dir / "drums.wav").write_bytes(b"x")
        raise RuntimeError("model failed")

    install_fake_demucs(monkeypatch, boom)
    with pytest.raises(RuntimeError, match="model failed"):
        stems_mod.separate(tone(tmp_path / "s.wav"), tmp_path / "stems")
    assert list((tmp_path / "stems").iterdir()) == []


def test_missing_marker_file_means_not_cached(tmp_path, monkeypatch):
    calls = install_fake_demucs(monkeypatch)
    song = tone(tmp_path / "song.wav")
    paths = stems_mod.separate(song, tmp_path / "stems")
    (paths["drums"].parent / "done.json").unlink()
    stems_mod.separate(song, tmp_path / "stems")
    assert len(calls) == 2


def test_separate_missing_audio(tmp_path):
    with pytest.raises(FileNotFoundError):
        stems_mod.separate(tmp_path / "nope.wav", tmp_path / "stems")


def test_run_demucs_without_package_raises_hint(tmp_path, monkeypatch):
    for mod in ("demucs", "demucs.pretrained", "demucs.apply"):
        monkeypatch.setitem(sys.modules, mod, None)
    with pytest.raises(MissingDependencyError, match="requirements-ai.txt"):
        stems_mod.separate(tone(tmp_path / "s.wav"), tmp_path / "stems")
    assert list((tmp_path / "stems").iterdir()) == []


def _kick(sr=SR):
    tk = np.arange(int(0.15 * sr)) / sr
    return np.sin(2 * np.pi * 60 * tk) * np.exp(-tk * 25)


def test_analysis_audio_drives_detection_but_mix_sets_duration(tmp_path):
    """Spikes on a 'drums stem' find kicks that are buried under a pad in the 'mix'."""
    seconds = 6.0
    n = int(seconds * SR)
    kicks = [1.0, 2.0, 3.0, 4.0]
    drums = np.zeros(n)
    k = _kick()
    for t in kicks:
        i = int(t * SR)
        drums[i:i + k.size] += k
    t = np.arange(n) / SR
    pad = 0.9 * np.sin(2 * np.pi * 440 * t) * (1 + 0.5 * np.sin(2 * np.pi * 3.3 * t))
    mix = pad + 0.02 * drums  # kicks almost inaudible in the mix
    sf.write(str(tmp_path / "mix.wav"), (0.5 * mix).astype(np.float32), SR)
    sf.write(str(tmp_path / "drums.wav"), (0.9 * drums[: n - SR // 2]).astype(np.float32), SR)  # shorter stem

    on_mix = analyze_beats(str(tmp_path / "mix.wav"), mode="spikes", min_level_db=-6.0, min_interval=0.3)
    on_drums = analyze_beats(str(tmp_path / "mix.wav"), mode="spikes", min_level_db=-6.0, min_interval=0.3,
                             analysis_audio=str(tmp_path / "drums.wav"))
    hits = lambda cuts: sum(any(abs(c - kt) < 0.06 for c in cuts) for kt in kicks)
    assert hits(on_drums["cut_points"]) == 4
    assert hits(on_mix["cut_points"]) < 4
    assert on_drums["duration"] == pytest.approx(seconds, abs=0.01)
    assert on_drums["cut_points"][-1] == pytest.approx(seconds, abs=0.01)


def test_quiet_stem_is_peak_matched_to_mix(tmp_path):
    n = int(4 * SR)
    k = _kick()
    stem = np.zeros(n)
    for t in (1.0, 2.0, 3.0):
        stem[int(t * SR):int(t * SR) + k.size] += k
    sf.write(str(tmp_path / "mix.wav"), (0.95 * stem / np.abs(stem).max()).astype(np.float32), SR)
    sf.write(str(tmp_path / "stem.wav"), (0.1 * stem / np.abs(stem).max()).astype(np.float32), SR)  # -20 dBFS
    r = analyze_beats(str(tmp_path / "mix.wav"), mode="spikes", analysis_audio=str(tmp_path / "stem.wav"),
                      min_interval=0.3, debug=True)
    assert len(r["cut_points"]) - 2 == 3  # default -4 dBFS gate passes after peak matching
    assert max(row["level_db"] for row in r["debug"]) == pytest.approx(20 * np.log10(0.95), abs=0.1)


def test_silent_stem_yields_no_cuts(tmp_path):
    tone(tmp_path / "mix.wav", seconds=2.0)
    sf.write(str(tmp_path / "vocals.wav"), np.zeros(2 * SR, dtype=np.float32), SR)
    r = analyze_beats(str(tmp_path / "mix.wav"), mode="spikes", analysis_audio=str(tmp_path / "vocals.wav"))
    assert r["cut_points"] == [0.0, pytest.approx(2.0, abs=0.01)]


def test_broken_install_counts_as_missing(monkeypatch, tmp_path):
    bad = tmp_path / "broken_pkg_for_test.py"
    bad.write_text("raise OSError('libfoo.so: cannot open shared object file')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert not available("broken_pkg_for_test")
    with pytest.raises(MissingDependencyError, match="libfoo"):
        require("broken_pkg_for_test", "--sections allin1", "allin1")
