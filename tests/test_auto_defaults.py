"""--auto defaults: real hits in spikes mode; --mode beats keeps --hits kick,snare --subdivide 4. Explicit flags win."""

import re

import pytest
import yaml

import main as cli
from main import parse_args
from src import auto_settings as auto
from tests.test_ai_beats import _accent_track

BASE = ["--audio", "a.wav", "--dry-run"]


def test_auto_turns_on_hits_and_subdivide():
    a = parse_args(BASE + ["--auto", "--mode", "beats"])
    assert a.hit_types == ["kick", "snare"] and a.subdivide == 4
    assert {"hits", "subdivide"} <= a.user_set


def test_without_auto_nothing_changes():
    a = parse_args(BASE)
    assert a.hit_types is None and a.subdivide == 1


@pytest.mark.parametrize("flags, hits, sub", [
    (["--hits", "kick"], ["kick"], 4),
    (["--subdivide", "2"], ["kick", "snare"], 2),
    (["--hits", "off"], None, 4),
    (["--hits", "none", "--subdivide", "1"], None, 1),
])
def test_explicit_flags_win(flags, hits, sub):
    a = parse_args(BASE + ["--auto", "--mode", "beats"] + flags)
    assert a.hit_types == hits and a.subdivide == sub


def test_preset_values_win(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("auto: true\nmode: beats\nhits: hat\nsubdivide: 2\n", encoding="utf-8")
    a = parse_args(BASE + ["--preset", str(p)])
    assert a.hit_types == ["hat"] and a.subdivide == 2


def test_min_interval_zero_is_kept_under_auto():
    a = parse_args(BASE + ["--auto", "--mode", "beats", "--min-interval", "0"])
    assert a.min_interval == 0.0 and "min_interval" in a.user_set


# ---- plain --auto: real hits, no grid ---------------------------------------------------------------


def test_plain_auto_is_spikes_on_hits_without_subdivision():
    a = parse_args(BASE + ["--auto"])
    assert a.mode == "spikes" and a.hit_types == ["kick", "snare"] and a.subdivide == 1
    assert "mode" not in a.user_set and a.detect_808 is False


@pytest.mark.parametrize("flags, mode", [
    (["--mode", "drops"], "drops"), (["--mode", "spikes", "--subdivide", "4"], "spikes"),
    (["--style", "smooth"], "beats"), (["--subdivide", "2"], "beats"), (["--beat-step", "2"], "beats"),
    (["--density", "auto"], "beats"), (["--cut-on", "downbeats"], "beats"),
    (["--subdivide", "1", "--density", "off", "--beat-step", "1"], "spikes"), (["--hits", "off"], "spikes"),
])
def test_mode_follows_the_user_and_grid_only_options(flags, mode):
    assert parse_args(BASE + ["--auto"] + flags).mode == mode


def _run(tmp_path, monkeypatch, capsys, *flags):
    """``(analyze_beats kwargs, table rows)`` of an --auto run with fake stems and tracker."""
    from src.ai import beat_tracking, stems

    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    seen = {}
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: seen.update(kw) or {
        "bpm": 120.0, "duration": 2.0, "cut_points": [0.0, 1.0, 2.0], "clip_count": 2, "debug": []})
    monkeypatch.setattr(auto, "available", lambda m: m.startswith(("beat_this", "demucs")))
    monkeypatch.setattr(stems, "separate", lambda a, d: {k: path for k in ("drums", "bass", "other", "vocals")})
    monkeypatch.setattr(beat_tracking, "track", lambda p, t: {
        "bpm": 120.0, "beats": [0.5 * i for i in range(15)], "downbeats": [0.0, 2.0], "tracker": t})
    assert cli.main(["--audio", path, "--dry-run", "--auto", *flags]) == 0
    rows = dict(re.findall(r"^(\S+)\s+\| (\S+)", capsys.readouterr().out, re.M))
    return seen, rows


def test_plain_auto_settings_and_table(tmp_path, monkeypatch, capsys):
    seen, rows = _run(tmp_path, monkeypatch, capsys)
    assert (seen["mode"], seen["min_interval"], seen["min_level_db"]) == ("spikes", 0.0, -5.0)
    assert (seen["snap_to_onset"], seen["lead_frames"], seen["gate"]) == (40.0, 2, "absolute")
    assert seen["hit_types"] == ["kick", "snare"] and "analysis_audio" in seen and "density" not in seen
    assert rows["mode"] == "spikes" and rows["min-level-db"] == "-5.0" and rows["analyze-on"] == "drums"


def test_options_win_over_the_plain_auto_set(tmp_path, monkeypatch, capsys):
    seen, rows = _run(tmp_path, monkeypatch, capsys, "--min-level-db", "-9", "--min-interval", "0.2",
                      "--analyze-on", "mix", "--lead-frames", "0", "--snap-to-onset", "15")
    assert (seen["min_level_db"], seen["min_interval"], seen["lead_frames"], seen["snap_to_onset"]) == (-9.0, 0.2, 0, 15.0)
    assert "analysis_audio" not in seen and rows["min-level-db"] == "-9.0"


def test_table_shows_the_level_gate_drops_mode_really_uses(tmp_path, monkeypatch, capsys):
    seen, rows = _run(tmp_path, monkeypatch, capsys, "--mode", "drops")
    assert seen["min_level_db"] is None and rows["min-level-db"] == "-4"  # analyze_beats' own default
    _, rows = _run(tmp_path, monkeypatch, capsys, "--mode", "beats")
    assert rows["min-level-db"] == "unset"  # beats mode really has no level gate


def test_808_detection_only_with_its_flag(tmp_path, monkeypatch, capsys):
    from src import drum_hits

    bass = []
    real = drum_hits.classify
    monkeypatch.setattr(drum_hits, "classify", lambda y, sr, b=None, **k: bass.append(b is not None) or real(y, sr, **k))
    for flags in ([], ["--mode", "beats"], ["--detect-808"], ["--mode", "beats", "--detect-808"]):
        _run(tmp_path, monkeypatch, capsys, *flags)
    assert bass == [False, False, True, True]


@pytest.mark.parametrize("flags, on", [
    ([], True), (["--no-match-snares"], False), (["--mode", "beats"], False), (["--mode", "beats", "--match-snares"], True),
])
def test_match_snares_is_on_in_auto_spikes_mode_only(tmp_path, monkeypatch, capsys, flags, on):
    from src import drum_hits

    seen = []
    real = drum_hits.classify
    monkeypatch.setattr(drum_hits, "classify", lambda *a, **k: seen.append(k) or real(*a, **k))
    _, rows = _run(tmp_path, monkeypatch, capsys, *flags)
    assert [bool(k.get("snares_by_match")) for k in seen] == [on]
    if "--mode" not in flags:
        assert rows["match-snares"] == str(on)


def test_no_match_snares_row_without_hits(tmp_path, monkeypatch, capsys):
    assert "match-snares" not in _run(tmp_path, monkeypatch, capsys, "--hits", "off")[1]


def test_saved_auto_preset_reloads_to_the_same_run(tmp_path, monkeypatch, capsys):
    out = tmp_path / "p.yaml"
    seen, _ = _run(tmp_path, monkeypatch, capsys, "--save-preset", str(out))
    saved = yaml.safe_load(out.read_text())
    assert saved == {"mode": "spikes", "hits": "kick,snare", "auto": True}
    again, _ = _run(tmp_path, monkeypatch, capsys, "--preset", str(out))
    for k in ("mode", "min_level_db", "min_interval", "snap_to_onset", "lead_frames", "gate", "hit_types", "subdivide"):
        assert again[k] == seen[k]
    assert cli.main(["--auto", "--save-preset", str(out)]) == 0  # without --audio
    assert yaml.safe_load(out.read_text())["mode"] == "spikes"
