from pathlib import Path

import pytest
import yaml

from main import build_parser, load_preset, main, parse_args

ROOT = Path(__file__).resolve().parent.parent
BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def _write(tmp_path, text, name="p.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_why20sec_preset_values():
    args = parse_args(BASE + ["--preset", str(ROOT / "presets" / "why20sec.yaml")])
    assert args.mode == "beats"
    assert args.start_bpm == 175.0 and isinstance(args.start_bpm, float)
    assert args.min_level_db == -12.7
    assert args.beat_offset == -0.06
    assert args.seed == 42


def test_preset_fills_unset_options_and_keeps_other_defaults(tmp_path):
    preset = _write(tmp_path, "mode: spikes\nmin-interval: 0.25\nshuffle: true\n")
    args = parse_args(BASE + ["--preset", preset])
    assert (args.mode, args.min_interval, args.shuffle) == ("spikes", 0.25, True)
    assert args.min_bass == 0.0 and args.fps == 30


def test_explicit_flags_override_preset(tmp_path):
    preset = _write(tmp_path, "mode: spikes\nmin-interval: 0.25\nshuffle: true\nstart-bpm: 175\n")
    args = parse_args(["--preset", preset] + BASE + ["--mode", "drops", "--min-interval", "0",
                                                       "--no-shuffle", "--start-bpm", "90"])
    assert args.mode == "drops"
    assert args.min_interval == 0.0  # explicit 0 is never replaced by the preset
    assert args.shuffle is False and args.start_bpm == 90.0


def test_flag_order_does_not_matter(tmp_path):
    preset = _write(tmp_path, "beat-offset: -0.06\n")
    before = parse_args(["--beat-offset", "0.02", "--preset", preset] + BASE)
    after = parse_args(BASE + ["--preset", preset, "--beat-offset", "0.02"])
    assert before.beat_offset == after.beat_offset == 0.02


def test_preset_accepts_dest_and_dashed_keys(tmp_path):
    preset = _write(tmp_path, "min_level_db: -9\n--start-bpm: 128\nmin-interval: null\n")
    args = parse_args(BASE + ["--preset", preset])
    assert args.min_level_db == -9.0 and args.start_bpm == 128.0 and args.min_interval is None


def test_preset_can_hold_paths(tmp_path):
    preset = _write(tmp_path, "audio: song.mp3\nclips-dir: clips\noutput: o.mp4\n")
    args = parse_args(["--preset", preset])
    assert (args.audio, args.clips_dir, args.output) == ("song.mp3", "clips", "o.mp4")


def test_empty_preset_is_allowed(tmp_path):
    args = parse_args(BASE + ["--preset", _write(tmp_path, "")])
    assert args.mode == "beats"


def test_preset_values_are_validated_like_flags(tmp_path):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--preset", _write(tmp_path, "min-energy: 1.5\n")])
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--preset", _write(tmp_path, "min-interval: -0.1\n")])


@pytest.mark.parametrize("text", [
    "no-such-flag: 1\n",          # unknown key
    "mode: bars\n",               # invalid choice
    "shuffle: yes please\n",      # bool expected
    "start-bpm: fast\n",          # not a number
    "fps: 29.5\n",                # int expected
    "fps: true\n",                # bool for a number
    "beat-step: [1, 2]\n",        # list
    "- mode\n- beats\n",          # not a mapping
    "mode: [unclosed\n",          # invalid YAML
    "preset: other.yaml\n",       # presets can't chain
])
def test_bad_presets_rejected(tmp_path, text):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--preset", _write(tmp_path, text)])


def test_missing_preset_file_rejected(tmp_path):
    with pytest.raises(SystemExit):
        parse_args(BASE + ["--preset", str(tmp_path / "nope.yaml")])


def test_load_preset_converts_types(tmp_path):
    values = load_preset(_write(tmp_path, "start-bpm: 175\nfps: 25\nseed: '7'\n"), build_parser())
    assert values == {"start_bpm": 175.0, "fps": 25, "seed": 7}
    assert isinstance(values["start_bpm"], float)


def test_audio_still_required(tmp_path):
    with pytest.raises(SystemExit):
        parse_args(["--clips-dir", "c", "--output", "o.mp4"])


def test_save_preset_only_writes_and_exits(tmp_path, monkeypatch):
    import main as cli

    monkeypatch.setattr(cli, "analyze_beats", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    out = tmp_path / "sub" / "saved.yaml"
    assert main(["--mode", "spikes", "--min-interval", "0", "--snares", "--save-preset", str(out)]) == 0
    data = yaml.safe_load(out.read_text())
    assert data["mode"] == "spikes" and data["min-interval"] == 0.0 and data["snares"] is True
    assert "start-bpm" not in data  # None values are left out
    for key in ("audio", "clips-dir", "output", "dry-run", "preset", "save-preset"):
        assert key not in data


def test_saved_preset_round_trips(tmp_path, monkeypatch):
    src = ROOT / "presets" / "why20sec.yaml"
    out = tmp_path / "copy.yaml"
    assert main(["--preset", str(src), "--fps", "24", "--save-preset", str(out)]) == 0
    original = parse_args(BASE + ["--preset", str(src), "--fps", "24"])
    reloaded = parse_args(BASE + ["--preset", str(out)])
    for dest in vars(original):
        if dest not in ("preset", "save_preset", "user_set"):  # user_set: which options were chosen, differs by design
            assert getattr(original, dest) == getattr(reloaded, dest), dest


def test_save_preset_with_audio_continues_run(tmp_path, monkeypatch):
    import main as cli

    seen = {}
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: seen.update(kw) or {
        "bpm": 1.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1, "debug": []})
    out = tmp_path / "s.yaml"
    assert main(["--audio", "a.wav", "--dry-run", "--start-bpm", "140", "--save-preset", str(out)]) == 0
    assert seen["start_bpm"] == 140.0 and out.exists()


def test_preset_values_reach_the_analyzer(monkeypatch):
    import main as cli

    seen = {}
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: seen.update(kw) or {
        "bpm": 1.0, "duration": 1.0, "cut_points": [0.0, 1.0], "clip_count": 1, "debug": []})
    monkeypatch.setattr(cli, "build_video", lambda cuts, **kw: seen.update(build=kw) or kw["output_path"])
    assert main(BASE + ["--preset", str(ROOT / "presets" / "why20sec.yaml")]) == 0
    assert seen["start_bpm"] == 175.0 and seen["min_level_db"] == -12.7 and seen["beat_offset"] == -0.06
    assert seen["mode"] == "beats" and seen["build"]["seed"] == 42


def test_help_mentions_presets(capsys):
    with pytest.raises(SystemExit):
        parse_args(["--help"])
    text = capsys.readouterr().out
    assert "--preset" in text and "--save-preset" in text and "--no-shuffle" in text
