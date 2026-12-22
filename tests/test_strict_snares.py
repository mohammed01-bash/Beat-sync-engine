"""--strict-snares: the hat limit follows the spread of the song's own hats; off by default."""

import numpy as np
import soundfile as sf

import main as cli
from src import drum_hits as dh

SR = 44100


def _hits(monkeypatch, hat_step, odd, backbeat):
    """Six hats spaced ``hat_step`` dB apart, three K+S hits and one S-only hit, as fake spectra on one axis."""
    pos = [k * hat_step for k in range(6)] + [backbeat] * 3 + [odd]
    types = [{"hat"}] * 6 + [{"kick", "snare"}] * 3 + [{"snare"}]
    monkeypatch.setattr(dh, "hit_spectra", lambda y, sr, times: np.array(pos, float)[:, None])
    y = np.zeros(6 * SR, np.float32)
    times = 0.5 * np.arange(1, 11)
    y[(times * SR).astype(int)] = 0.9
    return {"times": times, "types": [set(t) for t in types]}, y


def test_the_limit_widens_to_the_songs_own_hats(monkeypatch):
    hits, y = _hits(monkeypatch, 2.0, -1.5, -12.0)  # 3.5 dB from its hats, 10.5 from the backbeat
    assert dh.drop_false_snares(hits, y, SR) is hits
    assert dh.drop_false_snares(hits, y, SR, strict=True)["types"][-1] == {"hat"}


def test_tight_hats_do_not_widen_it(monkeypatch):
    hits, y = _hits(monkeypatch, 0.5, -3.0, -12.0)  # as close, but this song's hats are all alike
    assert dh.drop_false_snares(hits, y, SR, strict=True) is hits


def test_the_margin_to_the_backbeat_still_counts(monkeypatch):
    hits, y = _hits(monkeypatch, 2.0, -1.5, -6.0)  # only 1 dB closer to the hats than to the backbeat
    assert dh.drop_false_snares(hits, y, SR, strict=True) is hits


def test_flag_is_off_by_default_and_reaches_the_classifier(tmp_path, monkeypatch):
    from src.ai import stems

    path = str(tmp_path / "s.wav")
    sf.write(path, 0.3 * np.random.default_rng(0).standard_normal(2 * SR), SR)
    monkeypatch.setattr(stems, "separate", lambda a, d: {k: path for k in ("drums", "bass", "other", "vocals")})
    seen, real = [], dh.classify
    monkeypatch.setattr(dh, "classify", lambda *a, **k: seen.append(k) or real(*a, **k))
    base = ["--audio", path, "--dry-run", "--mode", "spikes", "--hits", "snare"]
    assert cli.main(base) == 0 and cli.main(base + ["--strict-snares"]) == 0
    assert seen == [{}, {"strict_snares": True}]
    assert cli.parse_args(["--audio", "a", "--dry-run", "--auto"]).strict_snares is False
