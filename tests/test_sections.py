import sys
import types

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import sections as sec
from src.ai import MissingDependencyError

SR = 22050


def _three_part_song(path, parts=((8.0, "quiet"), (8.0, "loud"), (8.0, "quiet"))):
    rng = np.random.default_rng(0)
    chunks = []
    for seconds, kind in parts:
        t = np.arange(int(seconds * SR)) / SR
        if kind == "quiet":
            y = 0.05 * np.sin(2 * np.pi * 330 * t) + 0.03 * np.sin(2 * np.pi * 495 * t)
        else:
            y = 0.3 * rng.standard_normal(t.size) * (np.sin(2 * np.pi * 2 * t) > 0)
            y += 0.5 * np.sin(2 * np.pi * 55 * t)
        chunks.append(y)
    y = np.concatenate(chunks)
    sf.write(str(path), (0.9 * y / np.abs(y).max()).astype(np.float32), SR)
    return str(path)


def test_novelty_peaks_at_feature_change():
    feats = np.hstack([np.tile([[1.0], [0.0]], 40), np.tile([[0.0], [1.0]], 40)])
    nov = sec.novelty_curve(feats, half=8)
    assert int(np.argmax(nov)) in (39, 40, 41) and nov.max() == pytest.approx(1.0)


def test_novelty_degenerate_inputs():
    assert sec.novelty_curve(np.ones((3, 1)), 4).tolist() == [0.0]
    assert not sec.novelty_curve(np.ones((3, 50)), 4).any()  # constant features: no change


def test_pick_boundaries_spacing_and_ends():
    nov = np.zeros(200)
    for i, v in ((20, 1.0), (40, 0.9), (44, 0.95), (100, 0.8), (195, 1.0)):
        nov[i] = v
    # frame 0.25 s, duration 50 s, min 6 s: frame 20 (5 s) too close to the start, 195 (48.75 s) to the end
    assert sec.pick_boundaries(nov, 0.25, 50.0, 6.0) == [11.0, 25.0]
    assert sec.pick_boundaries(np.zeros(10), 0.25, 2.5) == []
    assert sec.pick_boundaries(np.zeros(0), 0.25, 0.0) == []


def test_snap_prefers_downbeats_then_beats():
    beats = np.array([1.0, 1.5, 2.0, 2.5, 3.0])
    downbeats = np.array([1.0, 3.0])
    assert sec.snap(2.6, beats, downbeats, 0.5) == 3.0
    assert sec.snap(2.1, beats, np.zeros(0), 0.5) == 2.0
    assert sec.snap(9.0, beats, downbeats, 0.5) == 9.0
    assert sec.snap(2.1, np.zeros(0), np.zeros(0), 0.5) == 2.1


def test_label_rules():
    loud = np.concatenate([np.full(40, -30.0), np.full(40, -12.0), np.full(40, -20.0), np.full(40, -11.0),
                           np.full(40, -28.0)])  # 10 s each at 0.25 s frames
    out = sec.label_sections([10.0, 20.0, 30.0, 40.0], 50.0, loud, [], 0.25)
    assert [s["label"] for s in out] == ["intro", "chorus", "verse", "chorus", "outro"]
    assert out[0]["start"] == 0.0 and out[-1]["end"] == 50.0
    with_drop = sec.label_sections([10.0, 20.0, 30.0, 40.0], 50.0, loud, [(29.0, 41.0)], 0.25)
    assert [s["label"] for s in with_drop] == ["intro", "chorus", "verse", "drop", "outro"]


def test_loud_middle_without_bass_drop_is_chorus():
    loud = np.concatenate([np.full(32, -30.0), np.full(32, -10.0), np.full(32, -29.0)])
    out = sec.label_sections([8.0, 16.0], 24.0, loud, [], 0.25)
    assert [s["label"] for s in out] == ["intro", "chorus", "outro"]


def test_quiet_section_inside_drop_is_not_a_drop():
    loud = np.concatenate([np.full(40, -10.0), np.full(40, -30.0), np.full(40, -10.0)])
    out = sec.label_sections([10.0, 20.0], 30.0, loud, [(0.0, 30.0)], 0.25)
    assert [s["label"] for s in out] == ["drop", "verse", "drop"]


def test_single_section_is_verse():
    out = sec.label_sections([], 10.0, np.full(40, -10.0), [], 0.25)
    assert out == [{"start": 0.0, "end": 10.0, "label": "verse", "loudness_db": -10.0}]


def test_librosa_fallback_finds_three_parts(tmp_path):
    song = _three_part_song(tmp_path / "s.wav")
    out = sec.detect_sections_librosa(song)
    starts = [s["start"] for s in out]
    assert len(out) == 3
    assert starts[1] == pytest.approx(8.0, abs=1.0) and starts[2] == pytest.approx(16.0, abs=1.0)
    assert [s["label"] for s in out] == ["intro", "drop", "outro"]  # loud part starts a 55 Hz bass drop
    assert out[-1]["end"] == pytest.approx(24.0, abs=0.05)
    for a, b in zip(out, out[1:]):
        assert a["end"] == b["start"]


def test_librosa_fallback_short_and_silent(tmp_path):
    sf.write(str(tmp_path / "z.wav"), np.zeros(3 * SR, dtype=np.float32), SR)
    out = sec.detect_sections_librosa(str(tmp_path / "z.wav"))
    assert [s["label"] for s in out] == ["verse"] and out[0]["end"] == pytest.approx(3.0)


def test_auto_falls_back_to_librosa_without_allin1(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "allin1", None)
    out, method = sec.detect_sections(_three_part_song(tmp_path / "s.wav"), "auto")
    assert method == "librosa" and out


def test_forced_allin1_without_package(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "allin1", None)
    with pytest.raises(MissingDependencyError, match="requirements-ai.txt"):
        sec.detect_sections(_three_part_song(tmp_path / "s.wav"), "allin1")


def test_allin1_with_fake_package(tmp_path, monkeypatch):
    Seg = types.SimpleNamespace
    fake = types.ModuleType("allin1")
    fake.analyze = lambda path: Seg(segments=[Seg(start=0.0, end=0.0, label="start"),
                                              Seg(start=0.0, end=8.0, label="intro"),
                                              Seg(start=8.0, end=16.0, label="chorus"),
                                              Seg(start=16.0, end=24.0, label="outro"),
                                              Seg(start=24.0, end=24.0, label="end")])
    monkeypatch.setitem(sys.modules, "allin1", fake)
    out, method = sec.detect_sections(_three_part_song(tmp_path / "s.wav"), "auto")
    assert method == "allin1"
    # allin1 labels are kept, except a section covered by a bass drop becomes "drop"
    assert [(s["start"], s["label"]) for s in out] == [(0.0, "intro"), (8.0, "drop"), (16.0, "outro")]


def test_invalid_method():
    with pytest.raises(ValueError):
        sec.detect_sections("x.wav", "msaf")


def test_cli_sections_printed_and_exported(tmp_path, monkeypatch, capsys):
    import csv
    import xml.etree.ElementTree as ET

    monkeypatch.setitem(sys.modules, "allin1", None)
    song = _three_part_song(tmp_path / "s.wav")
    out = tmp_path / "m"
    assert cli.main(["--audio", song, "--dry-run", "--sections", "--export-markers", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Sections (librosa): 0.00-" in printed and "intro" in printed
    rows = [r for r in csv.DictReader(open(out / "markers.csv", newline="")) if r["type"].startswith("section")]
    assert [r["label"] for r in rows[::2]] == ["intro", "drop", "outro"]
    assert "|C:ResolveColorYellow |M:Intro (section 1)" in (out / "markers.edl").read_text()
    names = [n for m in ET.parse(out / "timeline.fcpxml").getroot().iter("marker") for n in m.get("value").split(" / ")]
    assert "Drop (section 2)" in names
    import json
    data = json.loads((out / "markers.json").read_text())
    assert [m["label"] for m in data["markers"] if m["type"] == "section"] == ["intro", "drop", "outro"]


def test_cli_sections_off_by_default(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(sec, "detect_sections", lambda *a, **k: called.append(1))
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: {
        "bpm": 1.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1, "debug": []})
    assert cli.main(["--audio", "a.wav", "--dry-run"]) == 0 and not called
    assert cli.parse_args(["--audio", "a.wav", "--dry-run"]).section_method == "auto"
