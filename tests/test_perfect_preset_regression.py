"""presets/why20sec_perfect.yaml must keep giving exactly the same cuts.

``tests/data/why20sec_perfect_dryrun.txt`` is the --dry-run stdout of that
preset on input/Why20sec.mp3 recorded before the adaptive-cut options were
added. The full comparison needs the song (never committed) and Beat This!,
so it is skipped without them; the offline checks always run.
"""

import importlib.util
from pathlib import Path

import pytest

import main as cli
from tools.check_cut_timing import intended_from_debug

ROOT = Path(__file__).resolve().parents[1]
PRESET = ROOT / "presets" / "why20sec_perfect.yaml"
SONG = ROOT / "input" / "Why20sec.mp3"
RECORDED = (ROOT / "tests" / "data" / "why20sec_perfect_dryrun.txt").read_text(encoding="utf-8")


def test_recorded_output_has_the_48_segments():
    cuts = intended_from_debug(RECORDED)
    assert len(cuts) == 47 and "segments: 48" in RECORDED
    listed = RECORDED.split("Cuts (47): ")[1].split("\n")[0].split(", ")
    assert [f"{t:.3f}" for t in cuts] == listed


def test_preset_leaves_every_adaptive_option_off():
    args = cli.parse_args(["--preset", str(PRESET), "--audio", "x.mp3", "--dry-run"])
    assert (args.gate_source, args.gate, args.density, args.lead_frames, args.auto) == (
        "mix", "absolute", "off", 0, False)
    kw = cli.analyzer_kwargs(args)
    assert kw["gate"] == "absolute" and kw["lead_frames"] == 0 and kw["snap_to_onset"] == 0.0
    assert not cli.needs_stems(args)


@pytest.mark.skipif(not SONG.is_file() or importlib.util.find_spec("beat_this") is None,
                    reason="needs input/Why20sec.mp3 and Beat This! (requirements-ai.txt)")
def test_perfect_preset_output_is_byte_identical(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert cli.main(["--preset", str(PRESET.relative_to(ROOT)), "--audio", "input/Why20sec.mp3",
                     "--dry-run"]) == 0
    assert capsys.readouterr().out == RECORDED
