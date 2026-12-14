import pytest

from main import parse_args

BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def test_defaults():
    args = parse_args(BASE)
    assert args.min_energy == 0.0
    assert args.start_bpm is None
    assert args.mode == "beats"
    assert args.min_interval is None
    assert args.min_level_db is None  # analyzer applies -4.0 dBFS
    assert args.min_bass == 0.0
    assert args.target == "full"
    assert args.debug is False
    assert args.snares is False
    assert args.double_hit_interval is None  # analyzer uses min_interval
    assert (args.snare_min_db, args.snare_bass_min, args.snare_bass_max) == (-2.0, 0.18, 0.35)


def test_target_and_min_bass_flags(monkeypatch):
    args = parse_args(BASE + ["--mode", "spikes", "--target", "bass", "--min-bass", "0.4"])
    assert args.target == "bass" and args.min_bass == 0.4
    captured = _run_main(monkeypatch, BASE + ["--mode", "spikes", "--target", "bass", "--min-bass", "0.25"])
    assert captured["target"] == "bass" and captured["min_bass"] == 0.25


@pytest.mark.parametrize("value, expected", [("0", 0.0), ("0.1", 0.1), ("0.5", 0.5)])
def test_min_interval_override(value, expected):
    assert parse_args(BASE + ["--min-interval", value]).min_interval == expected


def test_mode_spikes_parses():
    assert parse_args(BASE + ["--mode", "spikes"]).mode == "spikes"


def test_mode_drops_parses():
    args = parse_args(BASE + ["--mode", "drops"])
    assert args.mode == "drops" and args.min_interval is None
    assert parse_args(BASE + ["--mode", "drops", "--min-interval", "0.3"]).min_interval == 0.3


@pytest.mark.parametrize("mode", ["beats", "spikes", "drops"])
def test_min_interval_zero_is_forwarded_exactly(monkeypatch, mode):
    assert _run_main(monkeypatch, BASE + ["--mode", mode, "--min-interval", "0"])["min_interval"] == 0.0


def test_min_level_db_and_debug_flags(monkeypatch):
    args = parse_args(BASE + ["--min-level-db", "-12.5", "--debug"])
    assert args.min_level_db == -12.5 and args.debug is True
    captured = _run_main(monkeypatch, BASE + ["--mode", "drops", "--min-level-db", "-8"])
    assert captured["min_level_db"] == -8.0


def test_beats_mode_forwards_min_level_db_only_when_passed(monkeypatch):
    assert _run_main(monkeypatch, BASE)["min_level_db"] is None
    captured = _run_main(monkeypatch, BASE + ["--min-level-db", "-12"])
    assert captured["mode"] == "beats" and captured["min_level_db"] == -12.0


def test_help_documents_min_level_db_in_beats_mode(capsys):
    with pytest.raises(SystemExit):
        parse_args(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "off in beats mode" in help_text


def test_debug_table_printed(monkeypatch, capsys):
    import main as cli

    row = {"time": 1.5, "gap": 0.5, "level_db": -3.2, "onset": 0.8, "bass": 0.4, "kept": False, "reason": "too close"}
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: {
        "bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 2.0], "clip_count": 1, "debug": [row]})
    monkeypatch.setattr(cli, "build_video", lambda *a, **kw: kw["output_path"])
    assert cli.main(BASE + ["--debug"]) == 0
    out = capsys.readouterr().out
    assert "Level(dB)" in out and "Kept" in out and "Bass" in out and "Gap" in out
    assert "no (too close)" in out and "-3.20" in out


def test_new_flags_parse():
    args = parse_args(BASE + ["--min-energy", "0.4", "--start-bpm", "128"])
    assert args.min_energy == 0.4
    assert args.start_bpm == 128.0


@pytest.mark.parametrize("extra", [["--min-energy", "1.2"], ["--min-energy", "-0.1"], ["--start-bpm", "0"],
                                   ["--mode", "bars"], ["--mode", "Spikes"],
                                   ["--min-interval", "-0.1"], ["--min-level-db", "nan"],
                                   ["--target", "mid"], ["--min-bass", "1.5"], ["--min-bass", "-0.1"],
                                   ["--snare-min-db", "inf"], ["--snare-bass-min", "-0.1"],
                                   ["--snare-bass-max", "1.2"],
                                   ["--snare-bass-min", "0.4", "--snare-bass-max", "0.3"],
                                   ["--double-hit-interval", "-0.1"], ["--double-hit-interval", "nan"]])
def test_invalid_flags_rejected(extra):
    with pytest.raises(SystemExit):
        parse_args(BASE + extra)


def _run_main(monkeypatch, argv):
    import main as cli

    captured = {}

    def fake_analyze(audio, **kw):
        captured.update(kw)
        return {"bpm": 120.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1}

    monkeypatch.setattr(cli, "analyze_beats", fake_analyze)
    monkeypatch.setattr(cli, "build_video", lambda *a, **kw: kw["output_path"])
    assert cli.main(argv) == 0
    return captured


def test_main_forwards_default_min_interval(monkeypatch):
    captured = _run_main(monkeypatch, BASE + ["--mode", "spikes"])
    assert captured["min_interval"] is None and captured["mode"] == "spikes"
    assert captured["min_level_db"] is None and captured["min_energy"] == 0.0 and captured["debug"] is False
    assert captured["target"] == "full" and captured["min_bass"] == 0.0


def test_main_forwards_explicit_min_interval(monkeypatch):
    assert _run_main(monkeypatch, BASE + ["--min-interval", "0.05"])["min_interval"] == 0.05


def test_main_forwards_drops_mode(monkeypatch):
    captured = _run_main(monkeypatch, BASE + ["--mode", "drops", "--beat-offset", "-0.033"])
    assert captured["mode"] == "drops"
    assert captured["min_interval"] is None
    assert captured["beat_offset"] == -0.033
    assert _run_main(monkeypatch, BASE + ["--mode", "drops", "--min-interval", "0.2"])["min_interval"] == 0.2


def test_main_drops_mode_end_to_end_analysis(tmp_path, monkeypatch):
    """--mode drops runs the real analyzer on a build-up + kick-drop track."""
    import main as cli
    from tests.test_audio_analyzer import _drop_track

    audio = _drop_track(tmp_path / "drop.wav")
    seen = {}

    def fake_build(cut_points, **kw):
        seen["cuts"] = cut_points
        return kw["output_path"]

    monkeypatch.setattr(cli, "build_video", fake_build)
    argv = ["--audio", audio, "--clips-dir", str(tmp_path), "--output", str(tmp_path / "o.mp4"), "--mode", "drops"]
    assert cli.main(argv) == 0
    cuts = seen["cuts"]
    assert any(abs(c - 8.0) <= 0.06 for c in cuts)
    assert sum(8.0 <= c < 15.9 for c in cuts) > sum(c < 7.9 for c in cuts[1:]) * 4


def test_snares_flags_forwarded(monkeypatch):
    captured = _run_main(monkeypatch, BASE + ["--mode", "spikes", "--min-bass", "0.5", "--snares",
                                              "--snare-min-db", "-3", "--snare-bass-min", "0.2",
                                              "--snare-bass-max", "0.3"])
    assert captured["snares"] is True and captured["min_bass"] == 0.5
    assert (captured["snare_min_db"], captured["snare_bass_min"], captured["snare_bass_max"]) == (-3.0, 0.2, 0.3)
    defaults = _run_main(monkeypatch, BASE + ["--mode", "spikes"])
    assert defaults["snares"] is False and defaults["snare_min_db"] == -2.0


def test_debug_table_shows_snare_reason():
    from main import format_debug_table

    rows = [{"time": 1.0, "gap": 1.0, "level_db": -1.0, "onset": 0.5, "bass": 0.25, "kept": True, "reason": "snare"},
            {"time": 2.0, "gap": 1.0, "level_db": -1.0, "onset": 0.5, "bass": 0.8, "kept": True, "reason": ""}]
    lines = format_debug_table(rows).splitlines()
    assert lines[2].endswith("yes (snare)") and lines[3].endswith("yes")


def test_double_hit_interval_forwarded(monkeypatch):
    captured = _run_main(monkeypatch, BASE + ["--mode", "spikes", "--min-interval", "0.25",
                                              "--double-hit-interval", "0.1"])
    assert captured["double_hit_interval"] == 0.1 and captured["min_interval"] == 0.25
    assert _run_main(monkeypatch, BASE + ["--mode", "spikes"])["double_hit_interval"] is None


def test_snare_after_flags(monkeypatch):
    args = parse_args(BASE)
    assert (args.snare_after_min, args.snare_after_max) == (0.14, 0.23)
    captured = _run_main(monkeypatch, BASE + ["--mode", "spikes", "--snares", "--min-interval", "0",
                                              "--snare-after-min", "0.1", "--snare-after-max", "0.2"])
    assert (captured["snare_after_min"], captured["snare_after_max"]) == (0.1, 0.2)
    assert captured["min_interval"] == 0.0


@pytest.mark.parametrize("extra", [["--snare-after-min", "-0.1"], ["--snare-after-max", "nan"],
                                   ["--snare-after-min", "0.3", "--snare-after-max", "0.2"]])
def test_invalid_snare_after_rejected(extra):
    with pytest.raises(SystemExit):
        parse_args(BASE + extra)


def test_dry_run_and_preview_defaults():
    args = parse_args(BASE)
    assert args.dry_run is False and args.preview is False


def test_dry_run_analyzes_without_rendering(monkeypatch, capsys):
    import main as cli

    seen = {}

    def fake_analyze(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 0.5, 1.25, 2.0], "clip_count": 3,
                "debug": [{"time": 0.5, "gap": 0.5, "level_db": -3.0, "onset": 0.9, "bass": 0.7,
                           "kept": True, "reason": ""}]}

    def no_build(*a, **kw):
        raise AssertionError("--dry-run must not render")

    monkeypatch.setattr(cli, "analyze_beats", fake_analyze)
    monkeypatch.setattr(cli, "build_video", no_build)
    assert cli.main(["--audio", "a.wav", "--dry-run"]) == 0  # no --clips-dir/--output needed
    out = capsys.readouterr().out
    assert seen["debug"] is True
    assert "Kept" in out and "Cuts (2): 0.500, 1.250" in out


@pytest.mark.parametrize("missing", [["--clips-dir", "c"], ["--output", "o.mp4"], []])
def test_clips_dir_and_output_required_without_dry_run(missing):
    with pytest.raises(SystemExit):
        parse_args(["--audio", "a.wav"] + missing)


def test_preview_forwarded(monkeypatch):
    import main as cli

    seen = {}
    monkeypatch.setattr(cli, "analyze_beats",
                        lambda audio, **kw: {"bpm": 1.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1})
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: seen.update(kw) or kw["output_path"])
    assert cli.main(BASE + ["--preview"]) == 0 and seen["preview"] is True
    assert cli.main(BASE) == 0 and seen["preview"] is False


def _fake_analysis(monkeypatch, cuts=(0.0, 0.5, 1.25, 2.0)):
    import main as cli

    seen = {}

    def fake_analyze(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": cuts[-1], "cut_points": list(cuts), "clip_count": len(cuts) - 1,
                "debug": []}

    monkeypatch.setattr(cli, "analyze_beats", fake_analyze)
    return cli, seen


def test_click_only_needs_no_clips_or_output(monkeypatch, capsys):
    cli, _ = _fake_analysis(monkeypatch)
    written = {}
    monkeypatch.setattr(cli, "write_click_track", lambda audio, times, out: written.update(
        audio=audio, times=list(times), out=out) or out)
    monkeypatch.setattr(cli, "build_video", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rendered")))
    assert cli.main(["--audio", "a.wav", "--click", "c.wav"]) == 0
    assert written == {"audio": "a.wav", "times": [0.5, 1.25], "out": "c.wav"}
    assert "Wrote click track c.wav" in capsys.readouterr().out


def test_click_with_clips_and_output_also_renders(monkeypatch):
    cli, _ = _fake_analysis(monkeypatch)
    rendered = {}
    monkeypatch.setattr(cli, "write_click_track", lambda audio, times, out: out)
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: rendered.update(kw) or kw["output_path"])
    assert cli.main(BASE + ["--click", "c.wav"]) == 0 and rendered["output_path"] == "out.mp4"


def test_click_with_only_one_of_clips_or_output_is_an_error():
    with pytest.raises(SystemExit):
        parse_args(["--audio", "a.wav", "--click", "c.wav", "--output", "o.mp4"])


def test_click_end_to_end_real_audio(tmp_path, monkeypatch):
    import numpy as np
    import soundfile as sf

    cli, _ = _fake_analysis(monkeypatch, cuts=(0.0, 0.5, 1.0))
    sr = 8000
    sf.write(str(tmp_path / "s.wav"), np.zeros(sr), sr)
    out = tmp_path / "click.wav"
    assert cli.main(["--audio", str(tmp_path / "s.wav"), "--click", str(out)]) == 0
    y, rate = sf.read(str(out))
    assert rate == sr and np.flatnonzero(np.abs(y) > 0.05)[0] == pytest.approx(0.5 * sr, abs=2)


def test_cache_defaults_and_no_cache(monkeypatch):
    cli, _ = _fake_analysis(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: seen.update(kw) or kw["output_path"])
    assert cli.main(BASE) == 0 and seen["cache_dir"] == ".cache/proxies"
    assert cli.main(BASE + ["--cache-dir", "/tmp/x"]) == 0 and seen["cache_dir"] == "/tmp/x"
    assert cli.main(BASE + ["--no-cache"]) == 0 and seen["cache_dir"] is None


def test_preset_can_disable_cache_and_flag_reenables(tmp_path, monkeypatch):
    cli, _ = _fake_analysis(monkeypatch)
    preset = tmp_path / "p.yaml"
    preset.write_text("cache: false\n")
    assert parse_args(BASE + ["--preset", str(preset)]).cache is False
    assert parse_args(BASE + ["--preset", str(preset), "--cache"]).cache is True


def test_clip_continuity_flags(monkeypatch):
    cli, _ = _fake_analysis(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: seen.update(kw) or kw["output_path"])
    assert cli.main(BASE) == 0
    assert seen["restart_clips"] is False and seen["min_clip_remain"] == 0.3
    assert cli.main(BASE + ["--restart-clips", "--min-clip-remain", "0"]) == 0
    assert seen["restart_clips"] is True and seen["min_clip_remain"] == 0.0


@pytest.mark.parametrize("value", ["-0.1", "nan", "inf"])
def test_invalid_min_clip_remain_rejected(value):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--min-clip-remain", value])


def test_export_markers_with_dry_run(tmp_path, monkeypatch):
    import json

    cli, seen = _fake_analysis(monkeypatch)
    monkeypatch.setattr(cli, "build_video", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rendered")))
    out = tmp_path / "markers"
    assert cli.main(["--audio", "a.wav", "--dry-run", "--export-markers", str(out), "--fps", "25"]) == 0
    assert seen["debug"] is True
    data = json.loads((out / "markers.json").read_text())
    assert [m["timecode"] for m in data["markers"]] == ["00:00:00:12", "00:00:01:06"]  # round(12.5) == 12, as in the renderer
    assert (out / "timeline.fcpxml").exists() and (out / "markers.edl").exists()


def test_export_markers_alone_needs_no_clips(tmp_path, monkeypatch):
    cli, seen = _fake_analysis(monkeypatch)
    monkeypatch.setattr(cli, "build_video", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rendered")))
    assert cli.main(["--audio", "a.wav", "--export-markers", str(tmp_path)]) == 0
    assert seen["debug"] is True and (tmp_path / "markers.csv").exists()


def test_export_markers_with_render(tmp_path, monkeypatch):
    cli, _ = _fake_analysis(monkeypatch)
    rendered = {}
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: rendered.update(kw) or kw["output_path"])
    assert cli.main(BASE + ["--export-markers", str(tmp_path)]) == 0
    assert rendered and (tmp_path / "markers.edl").exists()


@pytest.mark.parametrize("tc", ["01:00:00:30", "1:00:00:00", "bad"])
def test_invalid_timecode_start_rejected(tc):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--timecode-start", tc])


def test_timecode_start_validated_against_fps():
    assert parse_args(BASE + ["--timecode-start", "01:00:00:29"]).timecode_start == "01:00:00:29"
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--fps", "25", "--timecode-start", "01:00:00:29"])


def test_export_markers_drops_mode_end_to_end(tmp_path):
    """Real analyzer on a build-up + kick-drop track: drop section exported as a marker."""
    import csv

    import main as cli
    from tests.test_audio_analyzer import _drop_track

    audio = _drop_track(tmp_path / "drop.wav")
    out = tmp_path / "m"
    assert cli.main(["--audio", audio, "--mode", "drops", "--dry-run", "--export-markers", str(out)]) == 0
    with open(out / "markers.csv", newline="") as fh:
        rows = list(csv.DictReader(fh))
    types = [r["type"] for r in rows]
    assert "drop_start" in types and "drop_end" in types and "cut" in types
    start = float(next(r for r in rows if r["type"] == "drop_start")["time_s"])
    assert abs(start - 8.0) <= 0.1
    assert all(r["level_db"] for r in rows if r["type"] == "cut")
