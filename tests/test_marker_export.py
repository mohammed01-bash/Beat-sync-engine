import csv
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction

import numpy as np
import pytest
import soundfile as sf

from src.marker_export import (
    collect_markers,
    export_markers,
    frames_to_timecode,
    parse_timecode,
    seconds_to_frames,
)


def _row(t, level, bass, kept=True):
    return {"time": t, "gap": 0.0, "level_db": level, "onset": 0.5, "bass": bass, "kept": kept, "reason": ""}


def _analysis(drops=None):
    a = {
        "bpm": 120.0, "duration": 65.0,
        "cut_points": [0.0, 0.5, 1.0, 61.04, 65.0],
        "clip_count": 4,
        "debug": [_row(0.5, -3.214, 0.41), _row(0.75, -20.0, 0.1, kept=False), _row(1.0, -6.0, 0.2),
                  _row(61.04, -1.5, 0.9)],
    }
    if drops is not None:
        a["drops"] = drops
    return a


def _audio(tmp_path, seconds=1.0, sr=44100, channels=2):
    path = tmp_path / "song.wav"
    sf.write(str(path), np.zeros((int(seconds * sr), channels)), sr)
    return str(path)


def _rat(value):
    assert value.endswith("s")
    return Fraction(value[:-1])


@pytest.mark.parametrize("frames, fps, tc", [
    (0, 30, "00:00:00:00"), (29, 30, "00:00:00:29"), (30, 30, "00:00:01:00"),
    (1800, 30, "00:01:00:00"), (108000, 30, "01:00:00:00"), (86399 * 25 + 24, 25, "23:59:59:24"),
    (61, 24, "00:00:02:13"), (125, 60, "00:00:02:05"),
])
def test_frames_to_timecode(frames, fps, tc):
    assert frames_to_timecode(frames, fps) == tc
    assert parse_timecode(tc, fps) == frames


@pytest.mark.parametrize("tc, fps", [("1:00:00:00", 30), ("00:60:00:00", 30), ("00:00:60:00", 30),
                                     ("00:00:00:30", 30), ("00:00:00:25", 25), ("garbage", 30), ("", 30)])
def test_parse_timecode_rejects_invalid(tc, fps):
    with pytest.raises(ValueError):
        parse_timecode(tc, fps)


def test_timecode_rejects_bad_inputs():
    with pytest.raises(ValueError):
        frames_to_timecode(-1, 30)
    with pytest.raises(ValueError):
        frames_to_timecode(0, 0)


def test_seconds_to_frames_matches_renderer_rounding():
    assert [seconds_to_frames(t, 30) for t in (0.0, 0.016, 0.017, 1.0, 61.04)] == [0, 0, 1, 30, 1831]


def test_collect_markers_cuts_levels_and_drops():
    markers = collect_markers(_analysis(drops=[(0.75, 1.5)]))
    assert [(m["type"], m["name"], m["time"]) for m in markers] == [
        ("cut", "Cut 001", 0.5), ("drop", "Drop 1", 0.75), ("cut", "Cut 002", 1.0), ("cut", "Cut 003", 61.04)]
    assert markers[0]["level_db"] == -3.214 and markers[0]["bass"] == 0.41
    assert markers[1]["duration"] == 0.75 and markers[1]["level_db"] is None


def test_collect_markers_without_debug_or_cuts():
    markers = collect_markers({"cut_points": [0.0, 2.0, 4.0], "duration": 4.0})
    assert len(markers) == 1 and markers[0]["level_db"] is None
    assert collect_markers({"cut_points": [0.0, 4.0], "duration": 4.0}) == []


def test_export_writes_all_files(tmp_path):
    paths = export_markers(_analysis(), tmp_path / "out", 30, _audio(tmp_path))
    names = sorted(p.name for p in paths.values())
    assert names == ["import_markers.jsx", "markers.csv", "markers.edl", "markers.json", "timeline.fcpxml"]
    assert all(p.is_file() and p.stat().st_size > 0 for p in paths.values())


def test_csv_rows_and_timecodes(tmp_path):
    paths = export_markers(_analysis(drops=[(30.0, 45.5)]), tmp_path, 30, _audio(tmp_path))
    with open(paths["csv"], newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == ["time_s", "timecode", "type", "level_db", "bass", "label"]
    assert [(r["time_s"], r["timecode"], r["type"]) for r in rows] == [
        ("0.500", "00:00:00:15", "cut"), ("1.000", "00:00:01:00", "cut"),
        ("30.000", "00:00:30:00", "drop_start"), ("45.500", "00:00:45:15", "drop_end"),
        ("61.040", "00:01:01:01", "cut")]
    assert rows[0]["level_db"] == "-3.21" and rows[0]["bass"] == "0.410"
    assert rows[2]["level_db"] == "" and rows[2]["bass"] == ""


@pytest.mark.parametrize("fps, expected", [(24, "00:01:01:01"), (25, "00:01:01:01"), (60, "00:01:01:02")])
def test_timecodes_follow_output_fps(tmp_path, fps, expected):
    paths = export_markers(_analysis(), tmp_path, fps, _audio(tmp_path))
    data = json.loads(paths["json"].read_text())
    assert data["fps"] == fps
    assert data["markers"][-1]["timecode"] == expected
    assert data["markers"][-1]["frame"] == round(61.04 * fps)


def test_edl_is_cmx3600_with_resolve_markers(tmp_path):
    paths = export_markers(_analysis(drops=[(30.0, 45.5)]), tmp_path, 30, _audio(tmp_path))
    lines = paths["edl"].read_text().splitlines()
    assert lines[0] == "TITLE: song" and lines[1] == "FCM: NON-DROP FRAME"
    events = [l for l in lines if l[:3].isdigit()]
    comments = [l for l in lines if l.startswith(" |C:")]
    assert len(events) == len(comments) == 4
    fields = events[0].split()
    assert fields == ["001", "001", "V", "C", "00:00:00:15", "00:00:00:16", "00:00:00:15", "00:00:00:16"]
    assert comments[0] == " |C:ResolveColorBlue |M:Cut 001 |D:1"
    drop = events[2].split()
    assert drop[4] == "00:00:30:00" and drop[5] == "00:00:45:15" and drop[6:] == drop[4:6]
    assert comments[2] == " |C:ResolveColorRed |M:Drop 1 |D:465"
    for e in events:  # CMX3600 fixed columns: reel at 5 (8 wide), track at 14, transition at 20, source in at 29
        assert e[5:8] == "001" and e[14] == "V" and e[20] == "C" and e[29:40].count(":") == 3


def test_fcpxml_parses_and_markers_are_frame_accurate(tmp_path):
    analysis = _analysis(drops=[(30.0, 45.5)])
    paths = export_markers(analysis, tmp_path, 30, _audio(tmp_path, channels=2))
    text = paths["fcpxml"].read_text()
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>')
    root = ET.parse(paths["fcpxml"]).getroot()
    assert root.tag == "fcpxml" and root.get("version") == "1.9"
    fmt = root.find("resources/format")
    assert fmt.get("frameDuration") == "1/30s" and fmt.get("width") == "1920" and fmt.get("height") == "1080"
    asset = root.find("resources/asset")
    assert asset.get("hasAudio") == "1" and asset.get("audioRate") == "44100" and asset.get("audioChannels") == "2"
    assert asset.find("media-rep").get("src").startswith("file:///") and asset.find("media-rep").get("src").endswith("song.wav")
    seq = root.find("library/event/project/sequence")
    assert seq.get("format") == "r1" and seq.get("tcStart") == "0s" and seq.get("tcFormat") == "NDF"
    assert _rat(seq.get("duration")) == Fraction(65 * 30, 30)
    clip = seq.find("spine/asset-clip")
    assert clip.get("ref") == asset.get("id")
    markers = clip.findall("marker")
    assert [m.get("value") for m in markers] == ["Cut 001", "Cut 002", "Drop 1", "Cut 003"]
    starts = [_rat(m.get("start")) for m in markers]
    assert starts == [Fraction(15, 30), Fraction(30, 30), Fraction(900, 30), Fraction(1831, 30)]
    for s in starts:
        assert (s * 30).denominator == 1  # on a frame boundary
    assert _rat(markers[2].get("duration")) == Fraction(465, 30)
    assert _rat(markers[0].get("duration")) == Fraction(1, 30)
    assert "level -3.21 dB" in markers[0].get("note")


def test_fcpxml_vertical_and_other_fps(tmp_path):
    paths = export_markers(_analysis(), tmp_path, 25, _audio(tmp_path, sr=48000, channels=1),
                           resolution="1080x1920")
    root = ET.parse(paths["fcpxml"]).getroot()
    fmt = root.find("resources/format")
    assert (fmt.get("width"), fmt.get("height"), fmt.get("frameDuration")) == ("1080", "1920", "1/25s")
    assert fmt.get("name") is None
    seq = root.find("library/event/project/sequence")
    assert seq.get("audioRate") == "48k" and seq.get("audioLayout") == "mono"


def test_timecode_start_offsets_all_formats(tmp_path):
    paths = export_markers(_analysis(), tmp_path, 30, _audio(tmp_path), timecode_start="01:00:00:00")
    with open(paths["csv"], newline="") as fh:
        first = next(csv.DictReader(fh))
    assert first["time_s"] == "0.500" and first["timecode"] == "01:00:00:15"
    assert "01:00:00:15 01:00:00:16 01:00:00:15 01:00:00:16" in paths["edl"].read_text()
    root = ET.parse(paths["fcpxml"]).getroot()
    seq = root.find("library/event/project/sequence")
    assert _rat(seq.get("tcStart")) == 3600 and _rat(seq.find("spine/asset-clip").get("offset")) == 3600
    assert _rat(seq.find("spine/asset-clip/marker").get("start")) == Fraction(1, 2)  # clip-local
    assert json.loads(paths["json"].read_text())["markers"][0]["timecode"] == "01:00:00:15"


def test_markers_past_the_end_are_left_out_of_fcpxml(tmp_path):
    a = {"bpm": 1.0, "duration": 2.0, "cut_points": [0.0, 1.999, 2.0], "clip_count": 2, "drops": [(1.5, 3.0)]}
    paths = export_markers(a, tmp_path, 30, _audio(tmp_path))
    markers = ET.parse(paths["fcpxml"]).getroot().findall(".//marker")
    assert [m.get("value") for m in markers] == ["Drop 1"]  # 1.999 s rounds to frame 60 == end
    assert _rat(markers[0].get("duration")) == Fraction(15, 30)  # clamped to the clip


def test_no_cuts_still_writes_valid_files(tmp_path):
    paths = export_markers({"bpm": 0.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1},
                           tmp_path, 30, _audio(tmp_path))
    assert ET.parse(paths["fcpxml"]).getroot().findall(".//marker") == []
    assert json.loads(paths["json"].read_text())["markers"] == []
    assert paths["csv"].read_text().strip() == "time_s,timecode,type,level_db,bass,label"


def test_unreadable_audio_uses_defaults(tmp_path):
    paths = export_markers(_analysis(), tmp_path, 30, str(tmp_path / "missing.mp3"))
    asset = ET.parse(paths["fcpxml"]).getroot().find("resources/asset")
    assert asset.get("audioRate") == "48000"


def test_json_and_jsx(tmp_path):
    paths = export_markers(_analysis(drops=[(30.0, 45.5)]), tmp_path, 30, _audio(tmp_path))
    data = json.loads(paths["json"].read_text())
    assert data["timecode_start"] == "00:00:00:00" and data["duration"] == 65.0
    drop = [m for m in data["markers"] if m["type"] == "drop"][0]
    assert drop["duration"] == 15.5 and drop["duration_frames"] == 465
    jsx = paths["jsx"].read_text()
    assert "markers.json" in jsx and "MarkerValue" in jsx and "beginUndoGroup" in jsx
    assert "selectedLayers" in jsx and "markerProperty" in jsx


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_jsx_is_syntactically_valid(tmp_path):
    paths = export_markers(_analysis(), tmp_path, 30, _audio(tmp_path))
    js = tmp_path / "check.js"
    js.write_text(paths["jsx"].read_text())
    result = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_invalid_export_arguments(tmp_path):
    with pytest.raises(ValueError):
        export_markers(_analysis(), tmp_path, 0, _audio(tmp_path))
    with pytest.raises(ValueError):
        export_markers(_analysis(), tmp_path, 30, _audio(tmp_path), timecode_start="00:00:00:30")


# ---- DaVinci Resolve: one marker per frame, media paths --------------------------------------------------

def test_fcpxml_merges_markers_on_the_same_frame(tmp_path):
    """Resolve keeps one marker per frame: a cut on a downbeat becomes one marker carrying both."""
    analysis = _analysis(drops=[(1.0, 2.0)])
    analysis["downbeats"] = [0.5, 1.5]
    paths = export_markers(analysis, tmp_path, 30, _audio(tmp_path))
    markers = ET.parse(paths["fcpxml"]).getroot().findall(".//marker")
    starts = [m.get("start") for m in markers]
    assert len(starts) == len(set(starts))
    by_start = {m.get("start"): m for m in markers}
    both = by_start["15/30s"]
    assert both.get("value") == "Cut 001 / Bar 001" and both.get("note") == "level -3.21 dB, bass 0.410; downbeat"
    assert by_start["45/30s"].get("value") == "Bar 002"
    drop = by_start["30/30s"]  # cut 002 and the drop start share frame 30: the drop's duration is kept
    assert drop.get("value") == "Cut 002 / Drop 1" and _rat(drop.get("duration")) == Fraction(30, 30)
    # no marker is lost: every collected marker is named once
    in_fcpxml = [n for m in markers for n in m.get("value").split(" / ")]
    assert in_fcpxml == [m["name"] for m in collect_markers(analysis)] and len(markers) == 4


def test_fcpxml_media_paths_absolute_and_relative(tmp_path):
    song_dir = tmp_path / "my music"
    song_dir.mkdir()
    song = song_dir / "a song.wav"
    sf.write(str(song), np.zeros((4410, 2)), 44100)
    out = tmp_path / "exports" / "run 1"
    absolute = export_markers(_analysis(), out, 30, str(song))
    src = ET.parse(absolute["fcpxml"]).getroot().find(".//media-rep").get("src")
    assert src == song.resolve().as_uri() and src.startswith("file:///") and "%20" in src
    relative = export_markers(_analysis(), out, 30, str(song), media_paths="relative")
    src = ET.parse(relative["fcpxml"]).getroot().find(".//media-rep").get("src")
    assert src == "../../my%20music/a%20song.wav"
    # resolving the relative URL from the FCPXML's folder finds the song
    import urllib.parse
    assert (out / urllib.parse.unquote(src)).resolve() == song.resolve()
    with pytest.raises(ValueError):
        export_markers(_analysis(), out, 30, str(song), media_paths="nope")


def test_cli_marker_paths_flag(tmp_path, monkeypatch):
    import main as cli

    args = cli.parse_args(["--audio", "x.mp3", "--dry-run", "--export-markers", str(tmp_path),
                           "--marker-paths", "relative"])
    assert args.marker_paths == "relative"
    assert cli.parse_args(["--audio", "x.mp3", "--dry-run"]).marker_paths == "absolute"
    with pytest.raises(SystemExit):
        cli.parse_args(["--audio", "x.mp3", "--dry-run", "--marker-paths", "other"])
