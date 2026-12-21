"""Adaptive cuts: --gate-source, --gate relative, --density auto, --lead-frames and --auto's set."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from main import format_debug_table, parse_args
from src import adaptive
from src import audio_analyzer as aa
from src import auto_settings as auto
from src.audio_analyzer import _Candidate, _apply_density, _lead_cuts, _relative_gate, analyze_beats
from src.video_builder import cut_frames

SR = 22050
BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]
BEATS = [0.5 * k for k in range(1, 15)]  # 120 BPM grid, 0.5 .. 7.0


def _clicks(path, times, seconds=8.0, gains=None, freq=1000.0):
    y = np.zeros(int(seconds * SR), dtype=np.float32)
    n = int(0.02 * SR)
    click = (np.sin(2 * np.pi * freq * np.arange(n) / SR) * np.hanning(n)).astype(np.float32)
    for k, t in enumerate(times):
        i = int(round(t * SR))
        y[i:i + n] += (gains[k] if gains is not None else 1.0) * click
    sf.write(str(path), np.clip(y, -1, 1), SR)
    return str(path)


def _beats(times=BEATS):
    return {"bpm": 120.0, "beats": list(times), "downbeats": list(times[::4]), "tracker": "beatthis"}


def _interior(r):
    return r["cut_points"][1:-1]


@pytest.fixture(scope="module")
def songs(tmp_path_factory):
    """Mix: loud clicks on every beat, quiet ones on the off-beats. Drums: the reverse on odd beats."""
    d = tmp_path_factory.mktemp("adaptive")
    subs = [t + 0.25 for t in BEATS[:-1]]
    mix = _clicks(d / "mix.wav", BEATS + subs, gains=[0.9] * len(BEATS) + [0.05] * len(subs))
    # drums stem: odd beats silent, sub points loud for the first half only
    dr_times = [t for i, t in enumerate(BEATS) if i % 2 == 0] + [t for t in subs if t < 4.0]
    drums = _clicks(d / "drums.wav", dr_times, gains=[0.8] * len(dr_times))
    return {"mix": mix, "drums": drums, "subs": subs}


# ---- drum strength and the relative gate (unit) ------------------------------------------------

def test_drum_strength_weights_and_clamps():
    assert aa.drum_strength(1.0, 0.0) == pytest.approx(1.0)
    assert aa.drum_strength(0.0, -120.0) == 0.0
    assert aa.drum_strength(0.0, -15.0) == pytest.approx(0.75 * 0.5)
    assert aa.drum_strength(0.4, 5.0) == pytest.approx(0.25 * 0.4 + 0.75)  # above 0 dBFS clamps
    assert aa.drum_strength(0.2, -6.0) > aa.drum_strength(0.2, -12.0) > aa.drum_strength(0.9, -40.0) - 0.1


def _cand(t, onset, level, sub=0, **kw):
    return _Candidate(time=t, onset=onset, level_db=level, sub=sub, **kw)


def test_relative_gate_thresholds_are_per_group():
    mains = [_cand(i, 0.5, -3.0 - i) for i in range(5)]  # strengths fall with i
    subs = [_cand(10 + i, 0.1, -20.0 - i, sub=1) for i in range(5)]
    groups = _relative_gate(mains + subs, percentile=50, main_percentile=0)
    assert all(c.reason is None for c in mains)  # P0: every main passes
    assert [c.reason for c in subs] == [None, None, None, "weak", "weak"]
    assert groups["main"]["kept"] == 5 and groups["sub"] == {
        "percentile": 50, "threshold": pytest.approx(subs[2].strength, abs=1e-4), "count": 5, "kept": 3}
    # a sub point as strong as a weak beat still fails if it is weak for a sub point
    assert subs[0].strength < mains[-1].strength


def test_relative_gate_edges():
    assert _relative_gate([], 45) == {}
    only_main = [_cand(1, 0.5, -6.0), _cand(2, 0.5, -6.0)]
    g = _relative_gate(only_main, 100, 100)  # ties at the threshold are kept
    assert set(g) == {"main"} and all(c.reason is None for c in only_main)
    mixed = [_cand(1, 0.2, -6.0), _cand(2, 0.9, -1.0), _cand(3, 0.1, -9.0)]
    _relative_gate(mixed, 0, 100)
    assert [c.reason for c in mixed] == ["weak", None, "weak"]  # P100: only the strongest


def test_median_floor_drops_drumless_points_even_at_p0():
    mains = [_cand(i, 0.6, -3.0) for i in range(6)] + [_cand(9, 0.0, -26.0)]  # no drum on the last
    g = _relative_gate(mains, 45, main_percentile=0)
    assert [c.reason for c in mains] == [None] * 6 + ["weak"]
    assert g["main"]["threshold"] == pytest.approx(aa.GATE_MEDIAN_FLOOR * mains[0].strength, abs=1e-4)


def test_median_floor_keeps_uniform_groups():
    same = [_cand(i, 0.1, -25.0) for i in range(4)]  # weak but all alike: nothing stands out
    _relative_gate(same, 45, 0)
    assert all(c.reason is None for c in same)


def test_relative_gate_skips_dropped_and_hard_candidates():
    dropped = _cand(1, 0.0, -50.0, reason="quiet")
    hard = _cand(2, 0.0, -50.0, hard=True)
    live = [_cand(3, 0.5, -3.0), _cand(4, 0.6, -2.0)]
    g = _relative_gate([dropped, hard] + live, 45, 50)
    assert dropped.reason == "quiet" and hard.reason is None and g["main"]["count"] == 2


# ---- density (unit) ------------------------------------------------------------------------------

def _grid(times, n=2):
    grid, sub = aa._subdivide(np.asarray(times, float), n)
    return [_Candidate(time=float(t), sub=int(k)) for t, k in zip(grid, sub)]


def test_density_sub_beats_half_per_section():
    cands = _grid([0, 1, 2, 3, 4, 5, 6, 7, 8])
    secs = [{"start": 0.0, "end": 3.0, "density": "half"}, {"start": 3.0, "end": 6.0, "density": "beats"},
            {"start": 6.0, "end": 8.0, "density": "sub"}]
    _apply_density(cands, secs, np.array([0.0, 4.0, 8.0]))
    kept = [(c.time, c.sub) for c in cands if c.reason is None]
    assert kept == [(0, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (6.5, 1), (7, 0), (7.5, 1), (8, 0)]
    assert all(c.reason == "density" for c in cands if (c.time, c.sub) not in kept)


def test_density_half_keeps_the_downbeat_phase():
    cands = _grid([0, 1, 2, 3, 4], n=1)
    _apply_density(cands, [{"start": 0.0, "end": 4.0, "density": "half"}], np.array([1.0]))
    assert [c.time for c in cands if c.reason is None] == [1, 3]  # the last section owns its end


def test_density_without_sections_or_outside_them_keeps_everything():
    cands = _grid([0, 1, 2])
    _apply_density(cands, [], np.zeros(0))
    assert all(c.reason is None for c in cands)
    cands = _grid([0, 1, 2, 3])
    _apply_density(cands, [{"start": 0.0, "end": 1.0, "density": "beats"}], np.zeros(0))
    assert [c.time for c in cands if c.reason] == [0.5]  # points after the last section: all kept


def test_density_never_revives_dropped_points():
    cands = _grid([0, 1, 2])
    cands[0].reason = "quiet"
    _apply_density(cands, [{"start": 0.0, "end": 2.0, "density": "sub"}], np.zeros(0))
    assert cands[0].reason == "quiet"


@pytest.mark.parametrize("label, rel, bpm, expected", [
    ("verse", 0.0, 120, ("high", "sub")),
    ("drop", -5.0, 120, ("high", "sub")),
    ("verse", -4.0, 120, ("normal", "beats")),
    ("intro", -4.0, 140, ("low", "half")),
    ("intro", -4.0, 90, ("low", "beats")),
    ("intro", -1.0, 140, ("high", "sub")),  # a loud intro is energy, not a label
    ("chorus", -8.0, 175, ("low", "half")),
    ("break", -3.0, 120.0, ("low", "beats")),
])
def test_classify(label, rel, bpm, expected):
    assert adaptive.classify(label, rel, bpm) == expected


def test_plan_density_and_table():
    secs = [{"start": 0.0, "end": 8.0, "label": "intro"}, {"start": 8.0, "end": 20.0, "label": "chorus"}]
    plan = adaptive.plan_density(secs, [-24.0, -12.0], 150.0)
    assert [(p["energy"], p["density"], p["rel_db"]) for p in plan] == [("low", "half", -12.0),
                                                                        ("high", "sub", 0.0)]
    table = adaptive.format_section_table(plan, "librosa")
    assert "Density sections (librosa)" in table and "low: every 2nd beat" in table
    assert "high: beats + sub points" in table and "  8.00 |   20.00 | chorus" in table
    assert adaptive.plan_density([], [], 120.0) == []


def test_section_energy_tracks_loudness(tmp_path):
    t = np.arange(4 * SR) / SR
    y = np.where(t < 2, 0.05, 0.5) * np.sin(2 * np.pi * 220 * t)
    sf.write(str(tmp_path / "s.wav"), y.astype(np.float32), SR)
    quiet, loud = adaptive.section_energy(str(tmp_path / "s.wav"), [{"start": 0, "end": 2}, {"start": 2, "end": 4}])
    assert loud - quiet == pytest.approx(20.0, abs=0.5)


# ---- lead frames (unit) ----------------------------------------------------------------------------

def _kept(times):
    return [_Candidate(time=t, cut_time=t) for t in times]


@pytest.mark.parametrize("fps", [24, 25, 30, 50, 60])
def test_lead_is_whole_frames_at_any_fps(fps):
    times = [0.731, 1.402, 2.555, 3.019]
    cands = _kept(times)
    cuts = _lead_cuts(cands, 4.0, 2, fps)
    assert cut_frames(cuts[1:-1], fps) == [f - 2 for f in cut_frames(times, fps)]
    assert [c.lead for c in cands] == [2, 2, 2, 2]


def test_lead_never_crosses_merges_or_reaches_the_start():
    fps = 30
    cands = _kept([2 / fps, 10 / fps, 11 / fps, 12 / fps])
    cuts = _lead_cuts(cands, 2.0, 3, fps)
    frames = cut_frames(cuts[1:-1], fps)
    assert frames == [1, 7, 8, 9]  # first clamped to frame 1; the rest keep their order
    assert [c.lead for c in cands] == [1, 3, 3, 3]
    cands = _kept([5 / fps, 6 / fps])
    assert cut_frames(_lead_cuts(cands, 1.0, 10, fps)[1:-1], fps) == [1, 2]
    assert all(b > a for a, b in zip(frames, frames[1:]))


def test_lead_with_cuts_already_adjacent_keeps_them():
    fps = 30
    cands = _kept([1 / fps, 2 / fps])
    assert cut_frames(_lead_cuts(cands, 1.0, 2, fps)[1:-1], fps) == [1, 2]
    assert [c.lead for c in cands] == [0, 0]


def test_lead_zero_and_dropped_candidates():
    cands = _kept([1.0, 2.0]) + [_Candidate(time=1.5, cut_time=1.5, reason="weak")]
    assert _lead_cuts(cands, 3.0, 0, 30) == [0.0, 1.0, 2.0, 3.0]
    assert cands[2].lead == 0 and cands[2].cut_time == 1.5


# ---- analyze_beats integration --------------------------------------------------------------------

def test_defaults_add_no_keys(songs):
    r = analyze_beats(songs["mix"], beats=_beats(), debug=True)
    for key in ("gate", "gate_source", "density", "lead_frames", "fps"):
        assert key not in r
    assert not any(k in r["debug"][0] for k in ("strength", "lead"))


def test_gate_source_measures_level_and_onset_on_the_stem(songs):
    mix = analyze_beats(songs["mix"], beats=_beats(), debug=True)
    dr = analyze_beats(songs["mix"], beats=_beats(), debug=True, gate_audio=songs["drums"], gate_source="drums")
    assert dr["gate_source"] == "drums" and dr["bpm"] == mix["bpm"]
    lv_mix = {r["time"]: r["level_db"] for r in mix["debug"]}
    lv_dr = {r["time"]: r["level_db"] for r in dr["debug"]}
    assert lv_mix[1.0] > -3 and lv_dr[1.0] < -60  # odd beat: loud in the mix, silent on the drums
    assert lv_dr[1.5] > -3  # even beat on the drums stem (peak-matched to the mix)
    gated = analyze_beats(songs["mix"], beats=_beats(), min_level_db=-20.0, gate_audio=songs["drums"])
    assert _interior(gated) == [t for i, t in enumerate(BEATS) if i % 2 == 0]


def test_relative_gate_in_analysis(songs):
    r = analyze_beats(songs["mix"], beats=_beats(), subdivide=2, gate="relative", gate_percentile=50,
                      gate_main_percentile=0, debug=True, gate_audio=songs["drums"], gate_source="drums")
    g = r["gate"]
    assert g["mode"] == "relative" and set(g["groups"]) == {"main", "sub"}
    main = g["groups"]["main"]
    assert main["count"] == len(BEATS) and main["kept"] == len(BEATS[::2])  # odd beats: no drum, below the floor
    assert [x["time"] for x in r["debug"] if x["kept"] and not x.get("sub")] == BEATS[::2]
    kept_subs = [x["time"] for x in r["debug"] if x["kept"] and x.get("sub")]
    assert kept_subs and all(t < 4.0 for t in kept_subs)  # only the subs the drums stem plays
    assert all(x["strength"] is not None for x in r["debug"])
    assert any(x["reason"] == "weak" for x in r["debug"])


def test_relative_gate_absolute_floor_still_applies(songs):
    r = analyze_beats(songs["mix"], beats=_beats(), gate="relative", gate_main_percentile=0,
                      min_level_db=-20.0, gate_audio=songs["drums"])
    assert _interior(r) == [t for i, t in enumerate(BEATS) if i % 2 == 0]


def test_density_in_analysis(songs):
    plan = [{"start": 0.0, "end": 3.0, "density": "sub"}, {"start": 3.0, "end": 8.0, "density": "beats"}]
    r = analyze_beats(songs["mix"], beats=_beats(), density=plan, debug=True)
    assert r["subdivide"] == 2 and r["density"] == plan
    subs = [t for t in _interior(r) if (t * 4) % 2 == 1]
    assert subs == [t for t in songs["subs"] if t < 3.0]
    assert {x["reason"] for x in r["debug"] if not x["kept"]} == {"density"}


def test_snap_uses_the_gate_source(tmp_path):
    mix = _clicks(tmp_path / "m.wav", [1.0, 2.0, 3.0])
    drums = _clicks(tmp_path / "d.wav", [1.03, 2.03, 3.03])
    on_mix = analyze_beats(mix, beats=_beats([1.0, 2.0, 3.0]), snap_to_onset=40)
    on_dr = analyze_beats(mix, beats=_beats([1.0, 2.0, 3.0]), snap_to_onset=40, gate_audio=drums)
    assert all(abs(a - b) > 0.02 for a, b in zip(_interior(on_mix), _interior(on_dr)))
    hits = _onset_times(drums)
    assert all(np.min(np.abs(hits - t)) < 1e-6 for t in _interior(on_dr))


def _onset_times(path):
    return aa._onset_peaks(sf.read(path)[0].astype(np.float32), SR)[0]


def test_lead_after_snap_and_offset(tmp_path):
    mix = _clicks(tmp_path / "m.wav", [1.0, 2.0, 3.0])
    snapped = analyze_beats(mix, beats=_beats([1.0, 2.0, 3.0]), snap_to_onset=40, beat_offset=-0.01)
    led = analyze_beats(mix, beats=_beats([1.0, 2.0, 3.0]), snap_to_onset=40, beat_offset=-0.01,
                        lead_frames=2, fps=25, debug=True)
    assert cut_frames(_interior(led), 25) == [f - 2 for f in cut_frames(_interior(snapped), 25)]
    assert led["lead_frames"] == 2 and led["fps"] == 25
    assert [x["lead"] for x in led["debug"] if x["kept"]] == [2, 2, 2]


@pytest.mark.parametrize("kw", [{"gate": "loose"}, {"gate_percentile": 101}, {"gate_main_percentile": -1},
                                {"lead_frames": -1}, {"lead_frames": 1.5}, {"fps": 0},
                                {"density": [{"start": 0, "end": 1, "density": "dense"}]}])
def test_invalid_values(songs, kw):
    with pytest.raises(ValueError):
        analyze_beats(songs["mix"], beats=_beats(), **kw)


# ---- CLI --------------------------------------------------------------------------------------------

def test_cli_defaults_unchanged():
    a = parse_args(BASE)
    assert (a.gate_source, a.gate, a.density, a.lead_frames) == ("mix", "absolute", "off", 0)
    assert (a.gate_percentile, a.gate_main_percentile) == (45.0, 0.0)
    kw = cli.analyzer_kwargs(a)
    assert kw["gate"] == "absolute" and kw["lead_frames"] == 0 and not cli.needs_stems(a)


@pytest.mark.parametrize("bad", [["--gate-percentile", "120"], ["--gate-main-percentile", "-5"],
                                 ["--lead-frames", "-1"], ["--gate", "soft"], ["--density", "on"],
                                 ["--gate-source", "vocals"], ["--gate-percentile", "nan"]])
def test_cli_rejects_invalid(bad):
    with pytest.raises(SystemExit):
        parse_args(BASE + bad)


def _fake_analyze(monkeypatch, extra=None):
    seen = {}

    def fake(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": 4.0, "cut_points": [0.0, 2.0, 4.0], "clip_count": 2, "debug": [],
                **(extra or {})}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    return seen


def test_cli_gate_source_drums_separates_and_forwards(tmp_path, monkeypatch):
    from tests.ai_fakes import install_fake_demucs, tone

    install_fake_demucs(monkeypatch)
    seen = _fake_analyze(monkeypatch)
    song = tone(tmp_path / "s.wav")
    assert cli.main(["--audio", song, "--dry-run", "--gate-source", "drums", "--stems-dir",
                     str(tmp_path / "st")]) == 0
    assert seen["gate_audio"].endswith("drums.wav") and seen["gate_source"] == "drums"
    assert "analysis_audio" not in seen


def test_cli_density_auto_passes_a_plan(tmp_path, monkeypatch):
    seen = _fake_analyze(monkeypatch)
    plan = [{"start": 0.0, "end": 4.0, "density": "sub"}]
    monkeypatch.setattr(adaptive, "density_sections", lambda *a, **k: (plan, "librosa"))
    assert cli.main(["--audio", "x.wav", "--dry-run", "--density", "auto"]) == 0
    assert seen["density"] == plan
    seen.clear()
    assert cli.main(["--audio", "x.wav", "--dry-run", "--density", "auto", "--mode", "spikes"]) == 0
    assert "density" not in seen  # beats mode only


def test_cli_debug_prints_adaptive_summary(monkeypatch, capsys):
    plan = adaptive.plan_density([{"start": 0.0, "end": 4.0, "label": "drop"}], [-10.0], 120.0)
    extra = {"gate_source": "drums", "density": plan, "density_method": "librosa", "lead_frames": 2, "fps": 30,
             "gate": {"mode": "relative", "groups": {
                 "main": {"percentile": 0.0, "threshold": 0.31, "count": 8, "kept": 8},
                 "sub": {"percentile": 45.0, "threshold": 0.52, "count": 7, "kept": 4}}}}
    _fake_analyze(monkeypatch, extra)
    assert cli.main(["--audio", "x.wav", "--dry-run", "--debug"]) == 0
    out = capsys.readouterr().out
    assert "Gate source: drums" in out
    assert "main P0: strength >= 0.310 (8/8 kept); sub P45: strength >= 0.520 (4/7 kept)" in out
    assert "Density sections (librosa)" in out and "high: beats + sub points" in out
    assert "Lead: cuts placed 2 frame(s) at 30 fps" in out


def test_adaptive_summary_empty_by_default():
    assert cli.adaptive_summary({"cut_points": [0.0, 1.0]}) == []


def test_debug_table_str_and_lead_columns():
    rows = [{"time": 0.9333, "gap": 0.9333, "level_db": -3.0, "onset": 0.5, "bass": 0.1, "kept": True,
             "reason": "", "downbeat": False, "strength": 0.6123, "lead": 2},
            {"time": 1.25, "gap": 0.3, "level_db": -30.0, "onset": 0.1, "bass": 0.1, "kept": False,
             "reason": "weak", "downbeat": False, "strength": 0.11, "lead": None}]
    lines = format_debug_table(rows).splitlines()
    assert lines[0].endswith("|   Str | Lead | Kept")
    assert lines[2].endswith("| 0.612 |   -2 | yes") and lines[3].endswith("| 0.110 |      | no (weak)")
    plain = format_debug_table([{k: v for k, v in rows[0].items() if k not in ("strength", "lead")}])
    assert "Str" not in plain and "Lead" not in plain


def test_new_flags_in_presets(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text("gate: relative\ngate-source: drums\ndensity: auto\nlead-frames: 3\ngate-percentile: 30\n")
    a = parse_args(BASE + ["--preset", str(p), "--lead-frames", "1"])
    assert (a.gate, a.gate_source, a.density, a.lead_frames, a.gate_percentile) == (
        "relative", "drums", "auto", 1, 30.0)


# ---- --auto -----------------------------------------------------------------------------------------

def test_adaptive_choices_all_installed(monkeypatch):
    monkeypatch.setattr(auto, "available", lambda m: True)
    rows = {c.dest: c for c in auto.adaptive_choices()}
    assert {d: c.value for d, c in rows.items()} == {
        "beat_tracker": "beatthis", "gate_source": "drums", "gate": "relative", "density": "auto",
        "snap_to_onset": 40.0, "lead_frames": 2}
    assert not any(c.overridden for c in rows.values())


def test_adaptive_choices_fallbacks(monkeypatch):
    monkeypatch.setattr(auto, "available", lambda m: m.startswith("madmom"))
    rows = {c.dest: c for c in auto.adaptive_choices()}
    assert rows["beat_tracker"].value == "madmom" and "not installed" in rows["beat_tracker"].why
    assert rows["gate_source"].value == "mix" and "Demucs not installed" in rows["gate_source"].why


def test_adaptive_choices_user_values_win(monkeypatch):
    monkeypatch.setattr(auto, "available", lambda m: True)
    rows = {c.dest: c for c in auto.adaptive_choices({"lead_frames", "gate"}, {"lead_frames": 3, "gate": "absolute"})}
    assert rows["lead_frames"].overridden and rows["lead_frames"].value == 3
    assert rows["gate"].value == "absolute" and not rows["density"].overridden


def test_cli_auto_turns_on_the_adaptive_set_and_explicit_flags_win(tmp_path, monkeypatch):
    from src.ai import beat_tracking
    from tests.ai_fakes import install_fake_demucs
    from tests.test_ai_beats import _accent_track

    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    install_fake_demucs(monkeypatch)
    monkeypatch.setattr(auto, "available", lambda m: m.startswith(("beat_this", "demucs")))
    monkeypatch.setattr(beat_tracking, "track", lambda p, t: {
        "bpm": 120.0, "beats": list(np.arange(0.5, 7.5, 0.5)), "downbeats": [0.5, 2.5], "tracker": t})
    monkeypatch.setattr(adaptive, "density_sections",
                        lambda *a, **k: ([{"start": 0.0, "end": 8.0, "density": "sub"}], "librosa"))
    seen = _fake_analyze(monkeypatch)
    st = str(tmp_path / "st")
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--hits", "off", "--subdivide", "1",
                     "--stems-dir", st]) == 0
    assert seen["gate_audio"].endswith("drums.wav") and seen["gate"] == "relative"
    assert seen["snap_to_onset"] == 40.0 and seen["lead_frames"] == 2 and seen["beats"]["tracker"] == "beatthis"
    assert seen["density"] and seen["mode"] == "beats" and seen["min_level_db"] is None
    assert seen["beat_offset"] == 0.0
    seen.clear()
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--hits", "off", "--stems-dir", st, "--lead-frames", "3",
                     "--beat-offset", "-0.02", "--gate-source", "mix", "--snap-to-onset", "0"]) == 0
    assert seen["lead_frames"] == 3 and seen["beat_offset"] == -0.02 and seen["snap_to_onset"] == 0.0
    assert "gate_audio" not in seen and seen["gate"] == "relative"


def test_density_keeps_listed_points():
    cands = _grid([0, 1, 2, 3])
    keep = {id(cands[1]), id(cands[2])}  # sub point 0.5 and beat 1 (dropped by "half")
    _apply_density(cands, [{"start": 0.0, "end": 3.0, "density": "half"}], np.array([0.0]), keep)
    assert [c.time for c in cands if c.reason is None] == [0, 0.5, 1, 2]
