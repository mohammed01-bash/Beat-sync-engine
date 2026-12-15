import sys

import pytest

import main as cli
from main import parse_args
from src.ai import stems as stems_mod
from tests.ai_fakes import install_fake_demucs, tone

BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def _fake_analyze(monkeypatch, extra=None):
    seen = {}

    def fake(audio, **kw):
        seen.update(kw, audio=audio)
        return {"bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 1.0, 2.0], "clip_count": 2,
                "debug": [], **(extra or {})}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    return seen


def test_ai_defaults_keep_previous_behavior():
    args = parse_args(BASE)
    assert (args.stems, args.analyze_on, args.beat_tracker, args.cut_on) == (False, "mix", "librosa", "beats")
    assert args.stems_dir == ".cache/stems"


@pytest.mark.parametrize("extra", [["--analyze-on", "piano"], ["--beat-tracker", "aubio"], ["--cut-on", "bars"]])
def test_invalid_ai_choices(extra):
    with pytest.raises(SystemExit):
        parse_args(BASE + extra)


def test_default_run_never_touches_ai(monkeypatch):
    seen = _fake_analyze(monkeypatch)
    monkeypatch.setattr(stems_mod, "separate", lambda *a, **k: pytest.fail("separated"))
    assert cli.main(["--audio", "a.wav", "--dry-run"]) == 0
    assert "analysis_audio" not in seen and "beats" not in seen and seen["cut_on"] == "beats"


def test_analyze_on_stem_uses_separated_file(tmp_path, monkeypatch):
    install_fake_demucs(monkeypatch)
    seen = _fake_analyze(monkeypatch)
    song = tone(tmp_path / "s.wav")
    argv = ["--audio", song, "--dry-run", "--analyze-on", "drums", "--stems-dir", str(tmp_path / "st")]
    assert cli.main(argv) == 0
    assert seen["analysis_audio"].endswith("drums.wav") and seen["audio"] == song
    assert str(tmp_path / "st") in seen["analysis_audio"]


def test_stems_flag_alone_separates_but_analyzes_mix(tmp_path, monkeypatch):
    calls = install_fake_demucs(monkeypatch)
    seen = _fake_analyze(monkeypatch)
    song = tone(tmp_path / "s.wav")
    assert cli.main(["--audio", song, "--dry-run", "--stems", "--stems-dir", str(tmp_path / "st")]) == 0
    assert len(calls) == 1 and "analysis_audio" not in seen


def test_stems_missing_dependency_is_a_clear_error(tmp_path, monkeypatch, capsys):
    for mod in ("demucs", "demucs.pretrained", "demucs.apply"):
        monkeypatch.setitem(sys.modules, mod, None)
    _fake_analyze(monkeypatch)
    song = tone(tmp_path / "s.wav")
    rc = cli.main(["--audio", song, "--dry-run", "--analyze-on", "drums", "--stems-dir", str(tmp_path / "st")])
    err = capsys.readouterr().err
    assert rc == 1 and "requirements-ai.txt" in err and "--stems" in err


def test_beat_tracker_missing_dependency(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "beat_this", None)
    monkeypatch.setitem(sys.modules, "beat_this.inference", None)
    _fake_analyze(monkeypatch)
    assert cli.main(["--audio", "a.wav", "--dry-run", "--beat-tracker", "beatthis"]) == 1
    assert "requirements-ai.txt" in capsys.readouterr().err


def test_beat_tracker_result_forwarded(monkeypatch, capsys):
    from src.ai import beat_tracking

    beats = {"bpm": 90.0, "beats": [0.5, 1.0], "downbeats": [0.5], "tracker": "beatthis"}
    monkeypatch.setattr(beat_tracking, "track", lambda path, tracker: beats if tracker == "beatthis" else None)
    seen = _fake_analyze(monkeypatch, {"downbeats": [0.5], "beat_tracker": "beatthis"})
    assert cli.main(["--audio", "a.wav", "--dry-run", "--beat-tracker", "beatthis", "--cut-on", "downbeats"]) == 0
    assert seen["beats"] == beats and seen["cut_on"] == "downbeats"
    assert "Downbeats (1, beatthis): 0.500" in capsys.readouterr().out


def test_beat_tracker_listens_to_chosen_stem(tmp_path, monkeypatch):
    from src.ai import beat_tracking

    install_fake_demucs(monkeypatch)
    heard = []
    monkeypatch.setattr(beat_tracking, "track", lambda path, tracker: heard.append(path) or
                        {"bpm": 1.0, "beats": [], "downbeats": [], "tracker": tracker})
    _fake_analyze(monkeypatch)
    song = tone(tmp_path / "s.wav")
    assert cli.main(["--audio", song, "--dry-run", "--beat-tracker", "madmom", "--analyze-on", "drums",
                     "--stems-dir", str(tmp_path / "st")]) == 0
    assert heard[0].endswith("drums.wav")


def test_debug_table_shows_downbeat_column():
    rows = [{"time": 1.0, "gap": 1.0, "level_db": -1.0, "onset": 0.5, "bass": 0.2, "kept": True,
             "reason": "", "downbeat": True},
            {"time": 1.5, "gap": 0.5, "level_db": -1.0, "onset": 0.5, "bass": 0.2, "kept": True, "reason": ""}]
    lines = cli.format_debug_table(rows).splitlines()
    assert "Bar" in lines[0] and lines[0].endswith("Kept")
    assert lines[2].split("|")[5].strip() == "1" and lines[3].split("|")[5].strip() == ""


def test_ai_options_in_presets(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("analyze-on: drums\nbeat-tracker: beatthis\ncut-on: downbeats\n")
    args = parse_args(BASE + ["--preset", str(p), "--cut-on", "beats"])
    assert (args.analyze_on, args.beat_tracker, args.cut_on) == ("drums", "beatthis", "beats")


def test_downbeats_exported_as_markers(tmp_path, monkeypatch):
    import csv

    _fake_analyze(monkeypatch, {"downbeats": [0.0, 1.0, 1.9, 2.5]})
    out = tmp_path / "m"
    assert cli.main(["--audio", tone(tmp_path / "s.wav"), "--dry-run", "--export-markers", str(out)]) == 0
    rows = list(csv.DictReader(open(out / "markers.csv", newline="")))
    assert [(r["time_s"], r["type"]) for r in rows] == [("0.000", "downbeat"), ("1.000", "cut"),
                                                        ("1.000", "downbeat"), ("1.900", "downbeat")]
    assert "|C:ResolveColorGreen |M:Bar 001 |D:1" in (out / "markers.edl").read_text()
