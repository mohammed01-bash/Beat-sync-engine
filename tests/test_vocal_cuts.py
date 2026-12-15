import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import vocal_cuts as vc
from tests.ai_fakes import install_fake_demucs

F = 0.01  # frame seconds


def _activity(spans, seconds=3.0):
    """Boolean activity with singing in the given (start, end) second spans."""
    a = np.zeros(int(round(seconds / F)), dtype=bool)
    for s, e in spans:
        a[int(round(s / F)):int(round(e / F))] = True
    return a


def test_activity_from_levels_threshold_and_cleanup():
    lv = np.full(300, -80.0)
    lv[50:150] = -20.0      # a word
    lv[100:102] = -60.0     # 20 ms dropout inside the word -> filled
    lv[200:202] = -20.0     # 20 ms blip -> removed
    lv[220:280] = -25.0     # another word
    act = vc.activity_from_levels(lv)
    assert act[50:150].all() and not act[200:202].any() and act[220:280].all()
    assert not act[150:220].any() and not act[:50].any()


def test_dips_between_connected_words_are_gaps():
    lv = np.full(200, -28.0)
    lv[95:105] = -40.0  # 12 dB dip, 100 ms
    act = vc.activity_from_levels(lv)
    assert not act[96:104].any() and act[:90].all() and act[110:].all()
    shallow = np.full(200, -28.0)
    shallow[95:105] = -32.0  # 4 dB dip: still the same word
    assert vc.activity_from_levels(shallow).all()


def test_activity_silence_and_empty():
    assert not vc.activity_from_levels(np.full(100, -120.0)).any()
    assert vc.activity_from_levels(np.zeros(0)).size == 0


def test_nearest_gap_time():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    assert vc.nearest_gap_time(act, F, 0.9, 0.08) is None  # gap point 1.01 is 0.11 away
    assert vc.nearest_gap_time(act, F, 1.05, 0.08) == pytest.approx(1.05)  # already in the gap
    assert vc.nearest_gap_time(act, F, 1.15, 0.08) == pytest.approx(1.09)  # into gap with 10 ms margin
    assert vc.nearest_gap_time(act, F, 0.97, 0.08) == pytest.approx(1.01)
    assert vc.nearest_gap_time(np.ones(100, dtype=bool), F, 0.5, 0.08) is None


def test_adjust_cuts_shift_keep_clear():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    cuts = [0.0, 0.3, 0.97, 1.5, 3.0]
    out, rows = vc.adjust_cuts(cuts, act, F, 0.08, "shift")
    assert out == [0.0, 0.3, 1.01, 1.5, 3.0]
    assert [r["action"] for r in rows] == ["clear", "shifted", "kept"]


def test_adjust_cuts_strict_drops():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    out, rows = vc.adjust_cuts([0.0, 0.3, 0.97, 1.5, 3.0], act, F, 0.08, "strict")
    assert out == [0.0, 0.3, 1.01, 3.0]
    assert rows[2] == {"time": 1.5, "new_time": None, "action": "dropped"}


def test_shift_max_zero_and_wide():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    out0, rows0 = vc.adjust_cuts([0.0, 0.97, 3.0], act, F, 0.0, "shift")
    assert out0 == [0.0, 0.97, 3.0] and rows0[0]["action"] == "kept"
    out_wide, _ = vc.adjust_cuts([0.0, 1.5, 3.0], act, F, 0.6, "shift")
    assert out_wide == [0.0, 1.09, 3.0]  # nearer than the trailing silence at 2.01
    out_tail, _ = vc.adjust_cuts([0.0, 1.9, 3.0], act, F, 0.2, "shift")
    assert out_tail == [0.0, 2.01, 3.0]


def test_shift_never_crosses_neighbours_or_breaks_min_interval():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    out, rows = vc.adjust_cuts([0.0, 0.97, 1.005, 3.0], act, F, 0.08, "shift")
    assert out == [0.0, 0.97, 1.005, 3.0]  # 0.97 -> 1.01 would pass the next cut (already in the gap)
    assert [r["action"] for r in rows] == ["kept", "clear"]
    out2, rows2 = vc.adjust_cuts([0.0, 0.99, 1.15, 3.0], act, F, 0.08, "shift", min_interval=0.1)
    # 0.99 -> 1.01 ok; 1.15 -> 1.09 would be 0.08 after 1.01 (< 0.1) -> treated as unreachable
    assert out2 == [0.0, 1.01, 1.15, 3.0] and rows2[1]["action"] == "kept"


def test_min_interval_zero_still_shifts():
    act = _activity([(0.5, 1.0), (1.1, 2.0)])
    out, _ = vc.adjust_cuts([0.0, 0.99, 1.15, 3.0], act, F, 0.08, "shift", min_interval=0.0)
    assert out == [0.0, 1.01, 1.09, 3.0]


def test_no_interior_cuts_and_bad_args():
    act = _activity([(0.5, 1.0)])
    assert vc.adjust_cuts([0.0, 3.0], act, F) == ([0.0, 3.0], [])
    with pytest.raises(ValueError):
        vc.adjust_cuts([0.0, 3.0], act, F, mode="off")
    with pytest.raises(ValueError):
        vc.adjust_cuts([0.0, 3.0], act, F, shift_max=-0.1)


def _vocal_stem(path, words, seconds=3.0, sr=22050):
    t = np.arange(int(seconds * sr)) / sr
    y = np.zeros_like(t)
    for s, e in words:
        m = (t >= s) & (t < e)
        y[m] = 0.5 * np.sin(2 * np.pi * 220 * t[m])
    sf.write(str(path), y.astype(np.float32), sr)
    return str(path)


def test_vocal_activity_from_stem(tmp_path):
    act, frame = vc.vocal_activity(_vocal_stem(tmp_path / "v.wav", [(0.5, 1.0), (1.1, 2.0)]))
    assert frame == F
    assert act[60:95].all() and act[115:195].all() and not act[102:108].any() and not act[220:].any()


def test_apply_to_analysis_updates_debug(tmp_path):
    stem = _vocal_stem(tmp_path / "v.wav", [(0.5, 1.0), (1.1, 2.0)])
    analysis = {"cut_points": [0.0, 0.3, 0.97, 1.5, 3.0], "clip_count": 4, "debug": [
        {"time": 0.3, "kept": True, "reason": ""}, {"time": 0.97, "kept": True, "reason": ""},
        {"time": 1.5, "kept": True, "reason": ""}, {"time": 2.5, "kept": False, "reason": "quiet"}]}
    vc.apply_to_analysis(analysis, stem, "strict", 0.08)
    assert analysis["cut_points"][:2] == [0.0, 0.3] and analysis["cut_points"][2] == pytest.approx(1.02, abs=0.025)
    assert analysis["clip_count"] == 3 and 0 < analysis["vocal_activity_ratio"] < 1
    dbg = analysis["debug"]
    assert dbg[1]["reason"].startswith("vocal gap +") and dbg[1]["time"] == analysis["cut_points"][2]
    assert dbg[2] == {"time": 1.5, "kept": False, "reason": "on vocals"}
    assert dbg[3]["reason"] == "quiet"


def test_cli_avoid_vocals_parsing():
    base = ["--audio", "a.wav", "--dry-run"]
    assert cli.parse_args(base).avoid_vocals == "off"
    assert cli.parse_args(base + ["--avoid-vocals"]).avoid_vocals == "shift"
    assert cli.parse_args(base + ["--avoid-vocals", "strict"]).avoid_vocals == "strict"
    assert cli.parse_args(base + ["--vocal-shift-max", "0"]).vocal_shift_max == 0.0
    assert cli.parse_args(base).vocal_shift_max == 0.08
    for bad in (["--avoid-vocals", "always"], ["--vocal-shift-max", "-1"], ["--vocal-shift-max", "nan"]):
        with pytest.raises(SystemExit):
            cli.parse_args(base + bad)


def test_cli_avoid_vocals_end_to_end(tmp_path, monkeypatch, capsys):
    def stems_with_vocals(audio_path, out_dir, model_name):
        y, sr = sf.read(str(audio_path))
        for name in ("drums", "bass", "other"):
            sf.write(str(out_dir / f"{name}.wav"), y, sr)
        _vocal_stem(out_dir / "vocals.wav", [(0.5, 1.0), (1.1, 2.0)], sr=sr)

    install_fake_demucs(monkeypatch, stems_with_vocals)
    sr = 22050
    sf.write(str(tmp_path / "s.wav"), np.zeros(3 * sr, dtype=np.float32), sr)
    monkeypatch.setattr(cli, "analyze_beats", lambda audio, **kw: {
        "bpm": 120.0, "duration": 3.0, "cut_points": [0.0, 0.3, 0.97, 1.5, 3.0], "clip_count": 4, "debug": []})
    argv = ["--audio", str(tmp_path / "s.wav"), "--dry-run", "--avoid-vocals", "strict",
            "--stems-dir", str(tmp_path / "st")]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert "Vocals (strict" in out and "1 cuts shifted to gaps" in out and "1 dropped" in out
    assert "Cuts (2): 0.300, 1.0" in out


def test_cli_preset_can_turn_avoid_vocals_off(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("avoid-vocals: strict\nvocal-shift-max: 0.05\n")
    args = cli.parse_args(["--audio", "a.wav", "--dry-run", "--preset", str(p), "--avoid-vocals", "off"])
    assert args.avoid_vocals == "off" and args.vocal_shift_max == 0.05
