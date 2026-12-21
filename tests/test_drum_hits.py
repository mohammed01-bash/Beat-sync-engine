"""--hits: drum-type classification (kick / snare+clap / hat), filtering, snapping, debug and clicks."""

import numpy as np
import pytest
import soundfile as sf

import main as cli
from main import format_debug_table, parse_args
from src import drum_hits as dh
from src import auto_settings as auto
from src.audio_analyzer import analyze_beats
from src.click_track import KIND_FREQ_HZ, write_click_track
from src.video_builder import cut_frames

SR = 44100
BASE = ["--audio", "a.wav", "--clips-dir", "clips", "--output", "out.mp4"]


def _kick(rng):
    t = np.arange(int(0.25 * SR)) / SR
    f = 50 + 70 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 18)


def _snare(rng):
    n = int(0.15 * SR)
    t = np.arange(n) / SR
    return 0.4 * np.sin(2 * np.pi * 200 * t) * np.exp(-t * 30) + 0.6 * rng.standard_normal(n) * np.exp(-t * 28)


def _hat(rng):
    n = int(0.05 * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    spec[np.fft.rfftfreq(n, 1 / SR) < 7000] = 0
    return 0.5 * np.fft.irfft(spec, n) / 0.3 * np.exp(-np.arange(n) / SR * 80)


SOUNDS = {"kick": _kick, "snare": _snare, "hat": _hat}
PATTERN = [(0.5, "kick"), (0.75, "hat"), (1.0, "snare"), (1.25, "hat"), (1.5, "kick"), (1.75, "hat"),
           (2.0, "snare"), (2.25, "hat"), (2.5, "kick"), (2.75, "hat"), (3.0, "snare"), (3.25, "hat"),
           (3.5, "kick"), (3.5, "hat"), (4.0, "snare"), (4.5, "kick")]


def _drums(path=None, pattern=PATTERN, seconds=5.0, gains=None):
    rng = np.random.default_rng(3)
    y = np.zeros(int(seconds * SR))
    for k, (t, kind) in enumerate(pattern):
        s = SOUNDS[kind](rng) * (gains[k] if gains else 1.0)
        i = int(round(t * SR))
        y[i:i + s.size] += s[: y.size - i]
    y = (0.8 * y / np.max(np.abs(y))).astype(np.float32)
    if path is not None:
        sf.write(str(path), y, SR)
        return str(path)
    return y


@pytest.fixture(scope="module")
def classified():
    return dh.classify(_drums(), SR)


def _types_at(hits, t, tol=0.03):
    i = np.flatnonzero(np.abs(hits["times"] - t) <= tol)
    return set().union(*[hits["types"][j] for j in i]) if i.size else None


# ---- parsing ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("kick", ["kick"]), ("kick,snare", ["kick", "snare"]), ("snare,kick", ["kick", "snare"]),
    ("all", ["kick", "snare", "hat"]), ("clap", ["snare"]), ("Hats", ["hat"]), ("kick+hat", ["kick", "hat"]),
    ("kick,kick,all", ["kick", "snare", "hat"]), (" snare , ", ["snare"])])
def test_parse_hit_types(text, expected):
    assert dh.parse_hit_types(text) == expected


@pytest.mark.parametrize("text", ["", ",", "tom", "kick,cowbell"])
def test_parse_hit_types_rejects(text):
    with pytest.raises(ValueError):
        dh.parse_hit_types(text)


def test_parse_strength_percentiles():
    assert dh.parse_strength_percentiles(None) == {"kick": 0.0, "snare": 0.0, "hat": 0.0}
    assert dh.parse_strength_percentiles("30") == {"kick": 30.0, "snare": 30.0, "hat": 30.0}
    assert dh.parse_strength_percentiles("kick=30, clap=10") == {"kick": 30.0, "snare": 10.0, "hat": 0.0}
    assert dh.parse_strength_percentiles("all=5,hat=50") == {"kick": 5.0, "snare": 5.0, "hat": 50.0}


@pytest.mark.parametrize("text", ["101", "kick=-1", "kick=x", "30,40", "tom=10", "kick=nan"])
def test_parse_strength_percentiles_rejects(text):
    with pytest.raises(ValueError):
        dh.parse_strength_percentiles(text)


def test_label_and_counts():
    assert dh.label({"snare", "kick"}) == "K+S" and dh.label(set()) == "" and dh.label({"hat"}) == "H"
    assert dh.counts([{"kick"}, {"kick", "hat"}, set()]) == {"kick": 2, "snare": 0, "hat": 1, "untyped": 1}


# ---- band classifier ----------------------------------------------------------------------------------

def test_classifier_tells_kick_snare_hat_apart(classified):
    for t, kind in PATTERN:
        if t == 3.5:
            continue
        assert _types_at(classified, t) == {kind}, (t, kind, _types_at(classified, t))


def test_classifier_finds_simultaneous_kick_and_hat(classified):
    assert _types_at(classified, 3.5) == {"kick", "hat"}


def test_classifier_thresholds_are_relative_to_the_song():
    quiet = dh.classify(_drums() * 0.05, SR)  # 26 dB quieter: same decisions
    loud = dh.classify(_drums(), SR)
    assert [sorted(s) for s in quiet["types"]] == [sorted(s) for s in loud["types"]]


def test_classifier_on_silence_and_empty():
    for y in (np.zeros(SR, dtype=np.float32), np.zeros(0, dtype=np.float32)):
        h = dh.classify(y, SR)
        assert h["times"].size == 0 and h["types"] == []
    feats = dh.band_features(np.zeros(SR, np.float32), SR, [])
    assert all(f["post"].size == 0 for f in feats.values())


def test_chosen_hits_percentile_per_type(classified):
    all_kicks = dh.chosen_hits(classified, ["kick"])
    assert all_kicks.sum() == dh.counts(classified["types"])["kick"]
    hits = {"times": np.array([1.0, 2.0, 3.0, 4.0]), "types": [{"kick"}, {"kick"}, {"snare"}, {"kick", "snare"}],
            "type_strength": {"kick": np.array([-1.0, -9.0, -50.0, -5.0]),
                              "snare": np.array([-50.0, -50.0, -2.0, -8.0]), "hat": np.zeros(4)}}
    assert dh.chosen_hits(hits, ["kick"]).tolist() == [True, True, False, True]
    assert dh.chosen_hits(hits, ["kick"], {"kick": 50}).tolist() == [True, False, False, True]
    assert dh.chosen_hits(hits, ["snare"], {"snare": 100}).tolist() == [False, False, True, False]
    assert dh.chosen_hits(hits, ["hat"]).tolist() == [False] * 4  # no hats in the song


# ---- analyze_beats with hits --------------------------------------------------------------------------

def _song(tmp_path):
    return _drums(tmp_path / "mix.wav")


def _beats(times):
    return {"bpm": 120.0, "beats": list(times), "downbeats": [], "tracker": "beatthis"}


def _hits(times, types, strengths=None):
    n = len(times)
    return {"times": np.asarray(times, float), "strengths": np.ones(n) if strengths is None else np.asarray(strengths),
            "types": [set(t) for t in types],
            "type_strength": {k: np.zeros(n) for k in dh.TYPES}}


GRID = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
FAKE = _hits([0.52, 1.01, 1.49, 2.03, 2.75, 3.47, 4.2],
             [{"kick"}, {"snare"}, {"kick"}, {"snare", "kick"}, {"hat"}, {"kick", "hat"}, {"kick"}])


def _interior(r):
    return r["cut_points"][1:-1]


def test_kick_hits_keep_and_snap(tmp_path):
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"], debug=True)
    assert _interior(r) == [0.52, 1.49, 2.03, 3.47]
    assert r["cut_hits"] == ["kick", "kick", "kick", "kick"]
    rows = {x["time"]: x for x in r["debug"]}
    assert rows[1.0]["reason"] == "no hit" and rows[1.0]["hit"] == "S"
    assert rows[2.5]["hit"] == "" and rows[3.47]["hit"] == "K+H" and rows[3.47]["snap_ms"] == pytest.approx(-30.0)
    assert r["hits"]["cuts"] == {"kick": 4} and r["hits"]["window_ms"] == 40.0


def test_kick_and_snare_and_all(tmp_path):
    ks = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick", "snare"])
    assert _interior(ks) == [0.52, 1.01, 1.49, 2.03, 3.47]
    assert ks["cut_hits"] == ["kick", "snare", "kick", "kick", "kick"]  # K+S counts as kick first
    sn = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["snare"])
    assert _interior(sn) == [1.01, 2.03] and sn["cut_hits"] == ["snare", "snare"]
    every = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick", "snare", "hat"])
    assert _interior(every) == [0.52, 1.01, 1.49, 2.03, 3.47]  # 2.75 is a hat but no grid point is near it


def test_hits_on_sub_points_too(tmp_path):
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), subdivide=2, drum_hits=FAKE, hit_types=["hat"])
    assert _interior(r) == [2.75, 3.47]


def test_hit_window_and_strength_percentile(tmp_path):
    narrow = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"],
                           hit_window_ms=25)
    assert _interior(narrow) == [0.52, 1.49]  # 2.03 and 3.47 are 30 ms off
    # the percentile thins sub points only: beats keep any chosen-type hit
    weak = _hits([0.52, 0.76, 1.01, 1.26], [{"kick"}] * 4)
    weak["type_strength"]["kick"] = np.array([-20.0, -20.0, -1.0, -1.0])
    r = analyze_beats(_song(tmp_path), beats=_beats([0.5, 1.0, 1.5]), subdivide=2, drum_hits=weak,
                      hit_types=["kick"], hit_percentiles={"kick": 50}, debug=True)
    assert _interior(r) == [0.52, 1.01, 1.26]  # weak kick on the beat 0.5 kept, on the sub point 0.75 not
    rows = {x["time"]: x for x in r["debug"]}
    assert rows[0.75]["hit"] == "k" and rows[0.75]["reason"] == "weak hit"
    assert rows[0.52]["hit"] == "K" and rows[0.52]["kept"]


def test_offset_and_lead_apply_after_the_hit_snap(tmp_path):
    base = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"])
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"],
                      beat_offset=-0.01, lead_frames=2, fps=30)
    assert cut_frames(_interior(r), 30) == [f - 2 for f in cut_frames([t - 0.01 for t in _interior(base)], 30)]


def test_hits_replace_the_general_snap(tmp_path):
    a = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"])
    b = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"], snap_to_onset=40)
    assert _interior(a) == _interior(b) and "snap_to_onset" not in b


def test_hits_after_other_gates(tmp_path):
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=FAKE, hit_types=["kick"],
                      min_level_db=0.5, debug=True)  # nothing is that loud
    assert _interior(r) == [] and all(x["reason"] in ("quiet",) for x in r["debug"])


def test_no_onsets_drops_everything(tmp_path):
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), drum_hits=_hits([], []), hit_types=["kick"])
    assert _interior(r) == [] and r["cut_hits"] == [] and r["hits"]["onsets"]["kick"] == 0


def test_one_hit_gives_one_cut_to_the_closest_point(tmp_path):
    hits = _hits([1.03], [{"kick"}])
    r = analyze_beats(_song(tmp_path), beats=_beats([1.0, 1.04, 2.0]), drum_hits=hits, hit_types=["kick"],
                      debug=True)
    assert _interior(r) == [1.03]  # 1.04 is closer; 1.0 has no other hit
    rows = {x["time"]: x for x in r["debug"] if not x["kept"]}
    assert rows[1.0]["reason"] == "hit taken" and rows[1.0]["hit"] == "K"


def test_competing_hit_goes_to_the_beat_over_a_closer_sub_point(tmp_path):
    hits = _hits([1.23], [{"kick"}])
    r = analyze_beats(_song(tmp_path), beats=_beats([1.0, 1.5, 2.0]), subdivide=8, drum_hits=hits,
                      hit_types=["kick"], debug=True)  # sub points every 62.5 ms: 1.1875 and 1.25 both reach 1.23
    assert _interior(r) == [1.23]
    hits = _hits([1.47], [{"kick"}])
    r = analyze_beats(_song(tmp_path), beats=_beats([1.0, 1.5, 2.0]), subdivide=8, drum_hits=hits,
                      hit_types=["kick"], debug=True)
    by_time = {x["time"]: x for x in r["debug"]}
    assert _interior(r) == [1.47] and by_time[1.47]["sub"] == 0  # the beat 1.5 wins over the sub point 1.4375
    assert by_time[1.4375]["reason"] == "hit taken"


def test_downbeat_wins_a_competing_hit_and_ignores_the_percentile(tmp_path):
    hits = _hits([0.985, 2.0], [{"kick"}, {"kick"}])
    hits["type_strength"]["kick"] = np.array([-30.0, 0.0])  # the downbeat's kick is the weakest
    # 0.95 is closer to the hit (35 ms) than the downbeat 1.04 (55 ms); 90 ms apart, beyond the downbeat tolerance
    beats = {"bpm": 120.0, "beats": [0.95, 1.04, 2.0], "downbeats": [1.04], "tracker": "beatthis"}
    r = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits, hit_types=["kick"],
                      hit_percentiles={"kick": 90}, hit_window_ms=60, debug=True)
    assert _interior(r) == [0.985, 2.0]
    rows = {x["time"]: x for x in r["debug"]}
    assert rows[0.985]["downbeat"] and rows[0.95]["reason"] == "hit taken"


def test_downbeat_near_the_start_is_not_dropped_for_spacing(tmp_path):
    hits = _hits([0.09, 0.5], [{"kick", "hat"}, {"kick"}])
    beats = {"bpm": 120.0, "beats": [0.08, 0.5, 1.0], "downbeats": [0.08], "tracker": "beatthis"}
    r = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits, hit_types=["kick"], min_interval=0.15)
    assert _interior(r) == [0.09, 0.5]
    beats["downbeats"] = []  # an ordinary beat this close to the start still respects min_interval
    r = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits, hit_types=["kick"], min_interval=0.15)
    assert _interior(r) == [0.5]


def test_too_close_keeps_the_stronger_hit(tmp_path):
    hits = _hits([1.0, 1.1, 2.0], [{"kick"}, {"snare"}, {"kick"}], strengths=[0.3, 0.9, 0.5])
    beats = {"bpm": 120.0, "beats": [1.0, 1.1, 2.0], "downbeats": [3.0], "tracker": "beatthis"}  # no downbeat near
    r = analyze_beats(_song(tmp_path), beats=beats, drum_hits=hits,
                      hit_types=["kick", "snare"], min_interval=0.2, debug=True)
    assert _interior(r) == [1.1, 2.0]  # the earlier, weaker 1.0 goes
    rows = {x["time"]: x for x in r["debug"]}
    assert rows[1.0]["reason"] == "too close" and r["cut_hits"] == ["snare", "kick"]


def test_hit_column_never_shows_a_counted_type_on_a_dropped_no_hit_row(tmp_path):
    song = _song(tmp_path)
    h = dh.classify(sf.read(song)[0].astype(np.float32), SR)
    r = analyze_beats(song, beats=_beats([0.5 * k for k in range(1, 10)]), subdivide=4, drum_hits=h,
                      hit_types=["kick", "snare"], hit_percentiles={"kick": 60, "snare": 60}, debug=True)
    for x in r["debug"]:
        if x["reason"] == "no hit":
            assert "K" not in x["hit"] and "S" not in x["hit"]
        if x["reason"] == "weak hit":
            assert x["hit"].replace("+H", "").replace("H+", "").islower()
    assert {x["reason"] for x in r["debug"] if not x["kept"]} <= {"no hit", "weak hit", "hit taken", "too close"}


def test_defaults_add_no_hit_keys(tmp_path):
    r = analyze_beats(_song(tmp_path), beats=_beats(GRID), debug=True, drum_hits=FAKE)
    assert "hits" not in r and "cut_hits" not in r and "hit" not in r["debug"][0]


@pytest.mark.parametrize("kw", [{"hit_types": ["tom"]}, {"hit_types": []}, {"hit_window_ms": 0},
                                {"hit_types": ["kick"], "drum_hits": None}])
def test_invalid_hit_arguments(tmp_path, kw):
    args = {"drum_hits": FAKE, **kw}
    with pytest.raises(ValueError):
        analyze_beats(_song(tmp_path), beats=_beats(GRID), **args)


def test_real_classifier_end_to_end(tmp_path):
    song = _song(tmp_path)
    h = dh.classify(sf.read(song)[0].astype(np.float32), SR)
    r = analyze_beats(song, beats=_beats([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5]), drum_hits=h,
                      hit_types=["kick"], debug=True)
    assert [round(t * 2) / 2 for t in _interior(r)] == [0.5, 1.5, 2.5, 3.5, 4.5]
    assert all(abs(t - g) <= 0.04 for t, g in zip(_interior(r), [0.5, 1.5, 2.5, 3.5, 4.5]))


# ---- CLI ----------------------------------------------------------------------------------------------

def test_cli_defaults_off():
    a = parse_args(BASE)
    assert a.hits is None and a.hit_types is None and a.drum_classifier == "bands"
    assert a.hit_percentiles == {"kick": 0.0, "snare": 0.0, "hat": 0.0}
    kw = cli.analyzer_kwargs(a)
    assert not any(k.startswith(("hit", "drum")) for k in kw) and not cli.needs_stems(a)


@pytest.mark.parametrize("bad", [["--hits", "tom"], ["--hits", ""], ["--hit-strength-percentile", "150"],
                                 ["--hit-strength-percentile", "kick=x"], ["--drum-classifier", "adtof"]])
def test_cli_rejects(bad):
    with pytest.raises(SystemExit):
        parse_args(BASE + bad)


def test_cli_parses_hits_and_percentiles():
    a = parse_args(BASE + ["--hits", "snare,kick", "--hit-strength-percentile", "kick=20"])
    assert a.hit_types == ["kick", "snare"] and a.hit_percentiles["kick"] == 20.0 and cli.needs_stems(a)


def _fake_run(monkeypatch, tmp_path, extra=None):
    from tests.ai_fakes import install_fake_demucs

    install_fake_demucs(monkeypatch)
    seen = {}

    def fake(audio, **kw):
        seen.update(kw)
        return {"bpm": 120.0, "duration": 4.0, "cut_points": [0.0, 1.0, 2.0, 4.0], "clip_count": 3, "debug": [],
                **(extra or {})}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    monkeypatch.setattr(dh, "classify", lambda y, sr, y_bass=None: seen.update(y_bass=y_bass) or FAKE)
    return seen


def test_cli_hits_classify_the_drums_stem(tmp_path, monkeypatch):
    seen = _fake_run(monkeypatch, tmp_path)
    song = _drums(tmp_path / "s.wav")
    st = str(tmp_path / "st")
    assert cli.main(["--audio", song, "--dry-run", "--hits", "kick,snare", "--stems-dir", st]) == 0
    assert seen["drum_hits"] is FAKE and seen["hit_types"] == ["kick", "snare"]
    assert seen["y_bass"] is not None  # the bass stem goes to the 808 detection
    assert seen["hit_window_ms"] == 40.0 and seen["hit_percentiles"]["snare"] == 0.0
    seen.clear()
    assert cli.main(["--audio", song, "--dry-run", "--hits", "kick", "--snap-to-onset", "25", "--stems-dir", st]) == 0
    assert seen["hit_window_ms"] == 25.0


def test_cli_auto_with_hits_replaces_the_relative_gate(tmp_path, monkeypatch):
    from src import adaptive
    from tests.test_ai_beats import _accent_track

    seen = _fake_run(monkeypatch, tmp_path)
    monkeypatch.setattr(auto, "available", lambda m: m.startswith("demucs"))
    monkeypatch.setattr(adaptive, "density_sections",
                        lambda *a, **k: ([{"start": 0.0, "end": 8.0, "density": "sub"}], "librosa"))
    path, _ = _accent_track(tmp_path / "a.wav", seconds=8.0)
    st = str(tmp_path / "st")
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--hits", "kick", "--stems-dir", st]) == 0
    assert seen["gate"] == "absolute" and seen["min_level_db"] is None and seen["hit_types"] == ["kick"]
    assert seen["lead_frames"] == 2 and seen["snap_to_onset"] == 40.0
    seen.clear()
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--hits", "kick", "--gate", "relative",
                     "--stems-dir", st]) == 0
    assert seen["gate"] == "relative"  # an explicit flag still wins
    seen.clear()
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--stems-dir", st]) == 0
    assert seen["gate"] == "absolute" and seen["hit_types"] == ["kick", "snare"]  # --auto default hits
    assert seen["subdivide"] == 4
    seen.clear()
    assert cli.main(["--audio", path, "--dry-run", "--auto", "--hits", "off", "--stems-dir", st]) == 0
    assert seen["gate"] == "relative" and "hit_types" not in seen  # --hits off: relative gate


def test_adaptive_choices_without_hits_unchanged(monkeypatch):
    monkeypatch.setattr(auto, "available", lambda m: True)
    assert [c.value for c in auto.adaptive_choices()] == [c.value for c in auto.adaptive_choices(hits=False)]
    assert {c.dest: c.value for c in auto.adaptive_choices(hits=True)}["gate"] == "absolute"


def test_cli_debug_hit_summary_and_click_kinds(tmp_path, monkeypatch, capsys):
    extra = {"hits": {"types": ["kick", "snare"], "window_ms": 40.0, "percentiles": {"kick": 20.0, "snare": 0.0},
                      "onsets": {"kick": 9, "snare": 4, "hat": 2, "untyped": 1}, "chosen_onsets": 12,
                      "cuts": {"kick": 1, "snare": 1}},
             "cut_hits": ["kick", "snare"]}
    _fake_run(monkeypatch, tmp_path, extra)
    got = {}
    monkeypatch.setattr(cli, "write_click_track", lambda a, t, o, **kw: got.update(kw, times=list(t)) or o)
    song = _drums(tmp_path / "s.wav")
    assert cli.main(["--audio", song, "--dry-run", "--debug", "--hits", "kick,snare", "--click", "c.wav",
                     "--stems-dir", str(tmp_path / "st")]) == 0
    out = capsys.readouterr().out
    assert ("Hits (bands, drums stem): onsets K 9, S 4, H 2, untyped 1; chosen K+S within +/-40 ms "
            "(kick P20): 12 hits; cuts K 1, S 1") in out
    assert got == {"kinds": ["kick", "snare"], "times": [1.0, 2.0]}


def test_debug_table_hit_column():
    row = {"time": 1.0, "gap": 1.0, "level_db": -3.0, "onset": 0.5, "bass": 0.1, "kept": True,
           "reason": "", "downbeat": False, "hit": "K+S"}
    lines = format_debug_table([row, {**row, "time": 1.5, "hit": "", "kept": False, "reason": "no hit"}]).splitlines()
    assert lines[0].endswith("| Hit   | Kept") and lines[2].endswith("| K+S   | yes")
    assert lines[3].endswith("|       | no (no hit)")
    assert "Hit" not in format_debug_table([{k: v for k, v in row.items() if k != "hit"}])


# ---- click pitches ------------------------------------------------------------------------------------

def _peak_freq(y, sr, t):
    seg = y[int(t * sr):int((t + 0.02) * sr)]
    spec = np.abs(np.fft.rfft(seg * np.hanning(seg.size), 8192))
    return np.fft.rfftfreq(8192, 1 / sr)[np.argmax(spec)]


def test_click_pitch_per_drum_type(tmp_path):
    song = tmp_path / "silence.wav"
    sf.write(str(song), np.zeros(3 * SR, np.float32), SR)
    out = write_click_track(str(song), [0.5, 1.0, 1.5, 2.0], str(tmp_path / "c.wav"),
                            kinds=["kick", "snare", "hat", None])
    y, sr = sf.read(out)
    freqs = [_peak_freq(y, sr, t) for t in (0.5, 1.0, 1.5, 2.0)]
    for f, want in zip(freqs, [KIND_FREQ_HZ["kick"], KIND_FREQ_HZ["snare"], KIND_FREQ_HZ["hat"], 2000.0]):
        assert f == pytest.approx(want, rel=0.15)


def test_click_kinds_length_must_match(tmp_path):
    song = tmp_path / "s.wav"
    sf.write(str(song), np.zeros(SR, np.float32), SR)
    with pytest.raises(ValueError):
        write_click_track(str(song), [0.5], str(tmp_path / "c.wav"), kinds=["kick", "snare"])


# ---- density never drops a typed hit --------------------------------------------------------------------

def test_density_keeps_points_with_their_own_chosen_hit(tmp_path):
    """A quiet section's density thins the grid but never removes a kick/snare on a sub point or half-dropped beat."""
    grid = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    hits = _hits([0.5, 0.76, 1.01, 1.74, 2.26, 2.5], [{"kick"}, {"kick"}, {"snare"}, {"hat"}, {"kick", "hat"}, {"kick"}])
    half = [{"start": 0.0, "end": 3.5, "density": "half"}]
    r = analyze_beats(_song(tmp_path), beats=_beats(grid), density=half, drum_hits=hits,
                      hit_types=["kick", "snare"], debug=True)
    # +1 of 0.5 (kick at 0.76), the half-dropped beat 1.0 (snare) and +1 of 2.0 (kick at 2.26) stay;
    # the hat-only sub point 1.75 is still thinned out by density.
    assert _interior(r) == [0.5, 0.76, 1.01, 2.26, 2.5]
    reasons = {round(row["time"], 3): row["reason"] for row in r["debug"]}
    assert reasons[1.75] == "density"
    without = analyze_beats(_song(tmp_path), beats=_beats(grid), density=half, debug=True)
    assert {round(row["time"], 3): row["reason"] for row in without["debug"]}[0.75] == "density"


# ---- fast rolls between grid points ---------------------------------------------------------------------

def test_roll_runs_need_regular_consecutive_hits():
    from src.audio_analyzer import _roll_runs

    t = np.array([0.0, 0.15, 0.30, 0.45, 1.2, 1.5, 1.6, 2.4])
    usable = np.ones(t.size, bool)
    gaps = _roll_runs(t, usable)
    assert np.allclose(gaps[:4], 0.15) and np.isinf(gaps[4:]).all()
    usable[1] = False  # 0.0, 0.30, 0.45: gaps 0.30 and 0.15 are not regular
    assert np.isinf(_roll_runs(t, usable)).all()


def test_triplet_roll_between_grid_points_gets_cuts(tmp_path):
    """Snares every beat/6 against a beat/4 grid: the sub points with nothing in their window take roll hits."""
    beats = [0.5, 1.4, 2.3]  # 0.9 s beats, sub points every 0.225 s
    roll = [0.5 + k * 0.15 for k in range(13)]  # triplet 16ths over both beats
    hits = _hits(roll, [{"snare"}] * len(roll))
    r = analyze_beats(_song(tmp_path), beats=_beats(beats), subdivide=4, drum_hits=hits,
                      hit_types=["kick", "snare"], debug=True)
    rows = {round(row["time"], 3): row for row in r["debug"] if row["kept"]}
    # every grid point cuts; the four in the gaps of the roll cut on a roll hit and say so
    assert len(_interior(r)) == 9 and len(set(_interior(r))) == 9
    assert sorted(row["hit"] for row in rows.values()).count("S~") == 4
    assert set(_interior(r)) <= {round(t, 6) for t in roll}


def test_slow_or_irregular_hits_off_the_grid_stay_no_hit(tmp_path):
    beats = [0.5, 1.4, 2.3]
    # off-grid snares 0.3 s apart: slower than the 0.225 s grid step, not a fast roll
    hits = _hits([0.5, 0.8, 1.1, 1.4, 1.7, 2.0, 2.3], [{"snare"}] * 7)
    r = analyze_beats(_song(tmp_path), beats=_beats(beats), subdivide=4, drum_hits=hits,
                      hit_types=["snare"], debug=True)
    assert all("~" not in (row.get("hit") or "") for row in r["debug"])



# ---- lone kicks just outside a beat's window --------------------------------------------------------------

def test_beat_takes_a_lone_kick_40_to_60_ms_away(tmp_path):
    """Beats with nothing in their +/-40 ms window take a free kick up to 60 ms away (grid lagging the kicks)."""
    beats = [0.5, 1.0, 1.5, 2.0, 2.5]
    hits = _hits([0.452, 0.945, 1.44, 1.93, 2.47], [{"kick"}, {"kick", "snare"}, {"kick"}, {"kick"}, {"kick"}])
    r = analyze_beats(_song(tmp_path), beats=_beats(beats), drum_hits=hits, hit_types=["kick", "snare"], debug=True)
    # 1.93 is 70 ms early: outside even the wider window; 2.47 is inside the normal window
    assert _interior(r) == [0.452, 0.945, 1.44, 2.47]
    labels = [row["hit"] for row in r["debug"] if row["kept"]]
    assert labels == ["K~", "K+S~", "K~", "K"]
    assert [row["reason"] for row in r["debug"] if not row["kept"]] == ["no hit"]


def test_lone_kick_window_is_only_for_beats_and_kicks(tmp_path):
    beats = [0.5, 1.0, 1.5]
    # a snare 50 ms early is not taken; a kick 50 ms from a sub point (1.25) is not taken
    hits = _hits([0.45, 1.30], [{"snare"}, {"kick"}])
    r = analyze_beats(_song(tmp_path), beats=_beats(beats), subdivide=2, drum_hits=hits,
                      hit_types=["kick", "snare"], debug=True)
    assert _interior(r) == []


def test_lone_kick_is_not_taken_when_closer_to_another_grid_point(tmp_path):
    beats = [0.5, 0.7, 0.9]  # with --subdivide 2: grid 0.5, 0.6, 0.7, ...
    # 55 ms after beat 0.5 but 45 ms before sub point 0.6 (outside its 40 ms window too): no cut
    hits = _hits([0.555], [{"kick"}])
    assert _interior(analyze_beats(_song(tmp_path), beats=_beats(beats), subdivide=2, drum_hits=hits,
                                   hit_types=["kick"])) == []
    hits = _hits([0.452], [{"kick"}])  # 48 ms before the first beat, nothing closer: taken
    assert _interior(analyze_beats(_song(tmp_path), beats=_beats(beats), subdivide=2, drum_hits=hits,
                                   hit_types=["kick"])) == [0.452]


def test_lone_kick_window_respects_a_narrower_hit_window(tmp_path):
    hits = _hits([0.45], [{"kick"}])
    assert _interior(analyze_beats(_song(tmp_path), beats=_beats([0.5, 1.0]), drum_hits=hits,
                                   hit_types=["kick"], hit_window_ms=25)) == []
