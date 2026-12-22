"""These runs must give byte-identical output to the recorded baselines.

``tests/fixtures/baselines/*.txt`` are the full stdout and ``*.cuts`` the cut
lists (one time per line). The four runs without --hits were recorded on tag
``before-drum-hits`` (``--auto --mode beats`` defaults to ``--hits kick,snare --subdivide 4``,
so those runs opt out with ``--hits off --subdivide 1``); the --hits runs are the configurations rated perfect.
The ``--auto`` runs were recorded when ``--auto`` meant the beat grid; it now needs ``--mode beats``,
and the settings table says so on its ``mode`` row: ``_expected`` changes that one line and nothing else.
The runs need
the songs in ``input/`` (never committed), Beat This! and, for ``--auto``,
cached Demucs stems; without them the run tests are skipped.
"""

import importlib.util
from pathlib import Path

import pytest

import main as cli
from src.ai import stems as stems_mod
from tools.check_cut_timing import intended_from_debug

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "tests" / "fixtures" / "baselines"
RUNS = {
    "why20sec_perfect": ["--preset", "presets/why20sec_perfect.yaml", "--audio", "input/Why20sec.mp3",
                         "--dry-run", "--debug"],
    "why20sec_auto": ["--audio", "input/Why20sec.mp3", "--auto", "--mode", "beats", "--hits", "off", "--subdivide", "1",
                     "--dry-run", "--debug"],
    "thug_auto": ["--audio", "input/thug.mp3", "--auto", "--mode", "beats", "--hits", "off", "--subdivide", "1",
                 "--dry-run", "--debug"],
    "daynight_auto": ["--audio", "input/daynight.mp3", "--auto", "--mode", "beats", "--hits", "off", "--subdivide", "1",
                     "--dry-run", "--debug"],
    # --hits runs rated perfect by ear (recorded before the competing-hit fix)
    "thug_auto_hits_ks_sub4": ["--audio", "input/thug.mp3", "--auto", "--mode", "beats", "--hits", "kick,snare", "--subdivide", "4",
                               "--dry-run", "--debug"],
    "daynight_auto_hits_ks_sub4": ["--audio", "input/daynight.mp3", "--auto", "--mode", "beats", "--hits", "kick,snare",
                                   "--subdivide", "4", "--dry-run", "--debug"],
    "daynight_perfect": ["--preset", "presets/daynight_perfect.yaml", "--audio", "input/daynight.mp3",
                         "--dry-run", "--debug"],
}


MODE_WHY = "--density auto needs the beat grid (sub points in loud sections)"
MODE_ROW = "mode          | beats    | "


def _expected(name):
    """The recorded stdout; with an explicit ``--mode beats`` the ``mode`` row reads ``set by you``."""
    text = (BASE / f"{name}.txt").read_text(encoding="utf-8")
    if "--mode" in RUNS[name]:
        assert text.count(MODE_ROW + MODE_WHY + "\n") == 1
        text = text.replace(MODE_ROW + MODE_WHY + "\n", f"{MODE_ROW}set by you (auto: {MODE_WHY})\n")
    return text


def _skip_reason(argv):
    song = ROOT / argv[argv.index("--audio") + 1]
    if not song.is_file():
        return f"needs {song.relative_to(ROOT)}"
    if importlib.util.find_spec("beat_this") is None:
        return "needs Beat This! (requirements-ai.txt)"
    preset = (ROOT / argv[1]).read_text(encoding="utf-8") if argv[0] == "--preset" else ""
    needs_stems = "--auto" in argv or "--hits" in argv or "hits:" in preset
    if needs_stems and not stems_mod.cached_stems(stems_mod.stem_dir(song, ROOT / ".cache" / "stems")):
        return "needs cached Demucs stems in .cache/stems (run the command once)"
    return None


@pytest.mark.parametrize("name", RUNS)
def test_recorded_cut_lists_match_their_logs(name):
    log = (BASE / f"{name}.txt").read_text(encoding="utf-8")
    cuts = (BASE / f"{name}.cuts").read_text(encoding="utf-8").split()
    assert [f"{t:.3f}" for t in intended_from_debug(log)] == cuts and cuts


@pytest.mark.parametrize("name", RUNS)
def test_output_is_byte_identical(name, capsys, monkeypatch):
    argv = RUNS[name]
    reason = _skip_reason(argv)
    if reason:
        pytest.skip(reason)
    monkeypatch.chdir(ROOT)
    assert cli.main(list(argv)) == 0
    out = capsys.readouterr().out
    assert out == _expected(name)
    assert out.split("Cuts (")[1].split(": ", 1)[1].split("\n")[0].split(", ") == \
        (BASE / f"{name}.cuts").read_text(encoding="utf-8").split()


@pytest.mark.parametrize("name", ["thug_auto_hits_ks_sub4", "daynight_auto_hits_ks_sub4"])
def test_auto_on_the_beat_grid_matches_the_hits_baseline(name, capsys, monkeypatch):
    """``--auto --mode beats`` alone defaults to ``--hits kick,snare --subdivide 4``: same output."""
    argv = [a for a in RUNS[name] if a not in ("--hits", "kick,snare", "--subdivide", "4")]
    reason = _skip_reason(RUNS[name])
    if reason:
        pytest.skip(reason)
    monkeypatch.chdir(ROOT)
    assert cli.main(argv) == 0
    assert capsys.readouterr().out == _expected(name)
