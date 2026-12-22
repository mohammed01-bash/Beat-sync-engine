"""--auto level limit per song: min(-5, P90 of the song's own kick/snare levels - 4), never below -12."""

import re

import numpy as np
import pytest
import soundfile as sf

import main as cli
from src import auto_settings as auto

SR = 22050


@pytest.mark.parametrize("levels, limit", [
    ([], -5.0), ([0.0] * 10, -5.0), ([-1.0] * 10, -5.0), ([-5.5] * 10, -9.5), ([-19.0] * 10, -12.0),
    (list(np.linspace(-20, -5, 11)), -10.5),  # P90 = -6.5
])
def test_song_level_limit(levels, limit):
    assert auto.song_level_limit(levels)[0] == pytest.approx(limit)


def _drums(path, spike):
    """Kicks every 0.5 s; with ``spike`` one much louder noise burst, which pushes them under -5 dBFS."""
    y = np.random.default_rng(0).normal(0, 1e-4, 8 * SR)
    t = np.arange(int(0.12 * SR)) / SR
    for k in range(1, 15):
        i = int(k * 0.5 * SR)
        y[i:i + t.size] += (0.45 if spike else 1.15) * np.sin(2 * np.pi * 60 * t) * np.exp(-t * 25)
    if spike:
        i = int(6.75 * SR)
        y[i:i + t.size] += 0.99 * np.random.default_rng(1).uniform(-1, 1, t.size) * np.exp(-t * 60)
    sf.write(path, y, SR, subtype="FLOAT")
    return str(path)


def _run(tmp_path, monkeypatch, capsys, spike, *flags):
    from src.ai import beat_tracking, stems

    path = _drums(tmp_path / "a.wav", spike)
    monkeypatch.setattr(auto, "available", lambda m: m.startswith(("beat_this", "demucs")))
    monkeypatch.setattr(stems, "separate", lambda a, d: {k: path for k in ("drums", "bass", "other", "vocals")})
    monkeypatch.setattr(beat_tracking, "track", lambda p, t: {
        "bpm": 120.0, "beats": [0.5 * i for i in range(16)], "downbeats": [0.0, 2.0], "tracker": t})
    assert cli.main(["--audio", path, "--dry-run", "--auto", *flags]) == 0
    out = capsys.readouterr().out
    limit, why = re.search(r"^min-level-db\s+\| (\S+)\s+\| (.*)$", out, re.M).groups()
    return float(limit), why, int(re.search(r"^Cuts \((\d+)\)", out, re.M).group(1))


def test_quiet_kicks_get_a_lower_limit_and_their_cuts(tmp_path, monkeypatch, capsys):
    limit, why, cuts = _run(tmp_path, monkeypatch, capsys, True)
    assert -12.0 <= limit < -5.0 and cuts >= 14
    assert "P90" in why and "instead of -5" in why
    assert _run(tmp_path, monkeypatch, capsys, True, "--min-level-db", "-5")[2] <= 1  # what the fixed limit did


def test_loud_kicks_keep_the_standard_limit(tmp_path, monkeypatch, capsys):
    limit, why, cuts = _run(tmp_path, monkeypatch, capsys, False)
    assert limit == -5.0 and cuts == 14 and "standard -5" in why


def test_explicit_limit_wins(tmp_path, monkeypatch, capsys):
    limit, why, _ = _run(tmp_path, monkeypatch, capsys, True, "--min-level-db", "-7.5")
    assert limit == -7.5 and why.startswith("set by you")


def test_only_the_analyzed_and_gated_drums_stem_is_measured(tmp_path, monkeypatch, capsys):
    assert _run(tmp_path, monkeypatch, capsys, True, "--analyze-on", "mix")[0] == -5.0
