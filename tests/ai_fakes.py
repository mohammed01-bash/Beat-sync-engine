"""Fake AI back-ends so tests run without torch/demucs/beat_this installed."""

from pathlib import Path

import numpy as np
import soundfile as sf

from src.ai import stems as stems_mod

SR = 22050


def write_fake_stems(audio_path, out_dir: Path, model_name: str, **_):
    """Stand-in for ``stems._run_demucs``: stems are scaled copies of the mix (vocals silent)."""
    y, sr = sf.read(str(audio_path), always_2d=True)
    for name, gain in (("drums", 1.0), ("bass", 0.5), ("other", 0.25), ("vocals", 0.0)):
        sf.write(str(out_dir / f"{name}.wav"), y * gain, sr)


def install_fake_demucs(monkeypatch, runner=write_fake_stems):
    calls = []

    def run(audio_path, out_dir, model_name):
        calls.append(audio_path)
        runner(audio_path, Path(out_dir), model_name)

    monkeypatch.setattr(stems_mod, "_run_demucs", run)
    return calls


def tone(path, seconds=2.0, sr=SR, freq=220.0, amp=0.5):
    t = np.arange(int(seconds * sr)) / sr
    sf.write(str(path), (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32), sr)
    return str(path)
