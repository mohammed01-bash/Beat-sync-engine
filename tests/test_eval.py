import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
ev = importlib.util.module_from_spec(_spec)
sys.modules["run_eval"] = ev  # dataclasses look their module up in sys.modules
_spec.loader.exec_module(ev)


def test_parse_annotation_comments_labels_and_meta():
    text = "# status: reviewed\n# audio: input/x.mp3\n# free comment here\n\n1.5 snare\n0.5\n  2.25   kick  drum \n"
    ann = ev.parse_annotation(text, "x")
    assert ann.times == [0.5, 1.5, 2.25] and ann.labels == ["", "snare", "kick  drum"]
    assert ann.meta == {"status": "reviewed", "audio": "input/x.mp3"}


@pytest.mark.parametrize("text", ["abc\n", "-0.5\n", "nan\n"])
def test_parse_annotation_rejects_bad_times(text):
    with pytest.raises(ValueError, match="line 1"):
        ev.parse_annotation(text, "x")


def test_empty_annotation():
    ann = ev.parse_annotation("# status: reviewed\n", "x")
    assert ann.times == [] and ann.meta["status"] == "reviewed"


def test_shipped_why20sec_annotation_is_marked_baseline():
    ann = ev.load_annotations(ROOT / "eval" / "annotations", ["Why20sec"])[0]
    assert ann.meta["status"] == "baseline, needs manual review"
    assert ann.meta["audio"] == "input/Why20sec.mp3"
    assert len(ann.times) > 20 and ann.times == sorted(ann.times)


def test_load_annotations_filters_and_reports_missing(tmp_path):
    (tmp_path / "a.txt").write_text("1.0\n")
    (tmp_path / "b.txt").write_text("2.0\n")
    assert [a.song for a in ev.load_annotations(tmp_path)] == ["a", "b"]
    assert [a.song for a in ev.load_annotations(tmp_path, ["b"])] == ["b"]
    with pytest.raises(FileNotFoundError, match="zzz"):
        ev.load_annotations(tmp_path, ["zzz"])


def test_find_audio(tmp_path):
    (tmp_path / "song.wav").write_bytes(b"x")
    ann = ev.parse_annotation("1.0\n", "song")
    assert ev.find_audio(ann, tmp_path) == tmp_path / "song.wav"
    other = tmp_path / "elsewhere.mp3"
    other.write_bytes(b"x")
    ann2 = ev.parse_annotation(f"# audio: {other}\n1.0\n", "song")
    assert ev.find_audio(ann2, tmp_path) == other
    with pytest.raises(FileNotFoundError):
        ev.find_audio(ev.parse_annotation("1.0\n", "missing"), tmp_path)


def test_score_perfect_shifted_and_missed():
    ref = [1.0, 2.0, 3.0, 4.0]
    perfect = ev.score(ref, ref)
    assert (perfect["f"], perfect["matched"], perfect["mean_offset_ms"]) == (1.0, 4, 0.0)
    near = ev.score(ref, [1.04, 2.04, 3.04, 4.04])  # inside +/-50 ms
    assert near["f"] == 1.0 and near["mean_offset_ms"] == pytest.approx(40.0)
    far = ev.score(ref, [1.06, 2.06, 3.06, 4.06])  # outside
    assert far["f"] == 0.0 and far["matched"] == 0 and far["mean_offset_ms"] is None
    half = ev.score(ref, [1.0, 2.0])
    assert half["p"] == 1.0 and half["r"] == 0.5 and half["f"] == pytest.approx(2 / 3)
    extra = ev.score(ref, ref + [5.0, 6.0, 7.0, 8.0])
    assert extra["p"] == 0.5 and extra["r"] == 1.0


def test_score_window_and_empty_lists():
    assert ev.score([1.0], [1.08], window=0.1)["f"] == 1.0
    assert ev.score([1.0], [1.08])["f"] == 0.0
    for ref, est in (([], [1.0]), ([1.0], []), ([], [])):
        s = ev.score(ref, est)
        assert s["f"] == 0.0 and s["matched"] == 0


def test_score_each_estimate_matches_once():
    s = ev.score([1.0, 1.02], [1.01])
    assert s["matched"] == 1 and s["r"] == 0.5


def test_parse_config():
    assert ev.parse_config("a=--mode spikes --min-interval 0") == ("a", ["--mode", "spikes", "--min-interval", "0"])
    assert ev.parse_config("plain=") == ("plain", [])
    assert ev.parse_config("q=--click 'my file.wav'")[1] == ["--click", "my file.wav"]
    for bad in ("noequals", "=--auto"):
        with pytest.raises(ValueError):
            ev.parse_config(bad)


def test_load_configs(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("a: --auto\nb: ''\nc:\n")
    assert ev.load_configs(f) == [("a", ["--auto"]), ("b", []), ("c", [])]
    f.write_text("- a\n")
    with pytest.raises(ValueError):
        ev.load_configs(f)


def test_shipped_configs_parse_as_cli_flags():
    import main as cli

    for name, argv in ev.load_configs(ROOT / "eval" / "configs.yaml"):
        cli.parse_args(argv + ["--audio", "a.wav", "--dry-run"])  # must not exit


def test_evaluate_rows_and_errors(tmp_path):
    (tmp_path / "s.wav").write_bytes(b"x")
    ann = ev.parse_annotation("1.0\n2.0\n", "s")

    def runner(audio, argv):
        if argv == ["boom"]:
            raise RuntimeError("--stems needs the optional package 'demucs' (x); install ...")
        if argv == ["bad"]:
            raise SystemExit(2)
        if argv == ["odd"]:
            raise OSError("cannot load audio")
        return [1.0, 2.01] if argv == ["good"] else [1.5]

    rows = ev.evaluate([ann], [("good", ["good"]), ("meh", []), ("boom", ["boom"]), ("bad", ["bad"]),
                               ("odd", ["odd"])], tmp_path, runner=runner, progress=lambda m: None)
    assert rows[4]["error"] == "cannot load audio"
    assert rows[0]["f"] == 1.0 and rows[1]["f"] == 0.0
    assert rows[2]["error"].startswith("--stems needs") and rows[3]["error"] == "invalid flags"
    table = ev.format_table(rows)
    lines = table.splitlines()
    assert "+/-50 ms" in lines[0]
    assert lines[3].split()[1] == "good" and "skipped:" in table


def test_format_table_mean_over_songs():
    rows = [{"song": s, "config": c, "f": f, "p": f, "r": f, "n_ref": 1, "n_est": 1, "matched": 1,
             "mean_offset_ms": 1.0} for s, c, f in (("a", "x", 1.0), ("b", "x", 0.5), ("a", "y", 0.0),
                                                     ("b", "y", 0.0))]
    text = ev.format_table(rows)
    assert "Mean F over songs" in text and "x                      0.750 (2 songs)" in text


def test_cut_times_runs_the_cli_pipeline(monkeypatch, tmp_path):
    import main as cli

    seen = {}

    def fake(audio, **kw):
        seen.update(kw)
        return {"bpm": 1.0, "duration": 3.0, "cut_points": [0.0, 1.0, 2.0, 3.0], "clip_count": 3, "debug": []}

    monkeypatch.setattr(cli, "analyze_beats", fake)
    assert ev.cut_times(tmp_path / "s.wav", ["--mode", "spikes", "--min-interval", "0"]) == [1.0, 2.0]
    assert seen["mode"] == "spikes" and seen["min_interval"] == 0.0


def test_write_baseline(tmp_path):
    audio = tmp_path / "s.wav"
    audio.write_bytes(b"x")
    out = ev.write_baseline("s", audio, "cfg", ["--auto"], tmp_path / "ann" / "s.txt",
                            runner=lambda a, argv: [0.5, 1.25])
    ann = ev.parse_annotation(out.read_text(), "s")
    assert ann.times == [0.5, 1.25] and ann.meta["status"] == ev.BASELINE_STATUS
    assert "config 'cfg' (--auto), 2 cuts" in out.read_text()


def test_main_write_baseline_refuses_overwrite(tmp_path, capsys):
    ann = tmp_path / "ann"
    ann.mkdir()
    (ann / "s.txt").write_text("1.0\n")
    (tmp_path / "s.wav").write_bytes(b"x")
    with pytest.raises(SystemExit):
        ev.main(["--annotations", str(ann), "--audio-dir", str(tmp_path), "--only-config",
                 "--config", "c=", "--write-baseline", "s", "--from-config", "c"])
    with pytest.raises(SystemExit):
        ev.main(["--annotations", str(ann), "--only-config", "--config", "c=", "--write-baseline", "s",
                 "--from-config", "nope"])


def test_main_end_to_end_with_fake_runner(tmp_path, monkeypatch, capsys):
    ann = tmp_path / "ann"
    ann.mkdir()
    (ann / "s.txt").write_text("# status: baseline, needs manual review\n1.0\n2.0\n")
    (tmp_path / "s.wav").write_bytes(b"x")
    monkeypatch.setattr(ev, "cut_times", lambda audio, argv: [1.0, 2.0] if argv else [1.0])
    rc = ev.main(["--annotations", str(ann), "--audio-dir", str(tmp_path), "--only-config",
                  "--config", "full=--auto", "--config", "half="])
    out = capsys.readouterr().out
    assert rc == 0 and "machine-made" in out
    assert out.index("full ") < out.index("half ")  # sorted by F


def test_main_rejects_bad_window_and_no_configs(tmp_path):
    with pytest.raises(SystemExit):
        ev.main(["--window", "0", "--only-config", "--config", "a="])
    with pytest.raises(SystemExit):
        ev.main(["--only-config", "--annotations", str(tmp_path)])
