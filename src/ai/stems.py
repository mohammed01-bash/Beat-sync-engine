"""Demucs (htdemucs) stem separation with a content-hash cache."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from src.ai import require

STEM_NAMES = ("drums", "bass", "other", "vocals")
DEFAULT_STEMS_DIR = ".cache/stems"
DEFAULT_MODEL = "htdemucs"


def file_hash(path: str | Path, chunk: int = 1 << 20) -> str:
    """SHA-256 of the file's bytes (hex)."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def stem_dir(audio_path: str | Path, cache_dir: str | Path = DEFAULT_STEMS_DIR,
             model: str = DEFAULT_MODEL) -> Path:
    """Cache folder of one song's stems: ``<cache>/<sha256[:16]>_<model>/``."""
    return Path(cache_dir) / f"{file_hash(audio_path)[:16]}_{model}"


def cached_stems(folder: Path) -> dict[str, Path] | None:
    paths = {name: folder / f"{name}.wav" for name in STEM_NAMES}
    if all(p.is_file() for p in paths.values()) and (folder / "done.json").is_file():
        return paths
    return None


def _run_demucs(audio_path: str, out_dir: Path, model_name: str) -> None:
    """Separate ``audio_path`` into ``out_dir/<stem>.wav`` (in-process, CPU).

    Audio is read and written with soundfile/librosa, so no torchaudio I/O
    backend is needed.
    """
    torch = require("torch", "--stems", "torch")
    pretrained = require("demucs.pretrained", "--stems", "demucs")
    apply = require("demucs.apply", "--stems", "demucs")
    import librosa

    model = pretrained.get_model(model_name)
    model.eval()
    sr = int(model.samplerate)
    y, _ = librosa.load(audio_path, sr=sr, mono=False)
    y = np.atleast_2d(y)
    if y.shape[0] == 1:
        y = np.repeat(y, model.audio_channels, axis=0)
    y = y[: model.audio_channels]
    wav = torch.from_numpy(np.ascontiguousarray(y, dtype=np.float32))
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    with torch.no_grad():
        sources = apply.apply_model(model, ((wav - mean) / std)[None], device="cpu",
                                    split=True, overlap=0.25, progress=True)[0]
    sources = sources * std + mean
    for name, source in zip(model.sources, sources):
        sf.write(str(out_dir / f"{name}.wav"), source.numpy().T, sr, subtype="FLOAT")


def separate(audio_path: str | Path, cache_dir: str | Path = DEFAULT_STEMS_DIR,
             model: str = DEFAULT_MODEL) -> dict[str, Path]:
    """Return ``{stem: wav path}`` for drums/bass/other/vocals, separating at most once per file.

    Stems are cached in ``<cache_dir>/<sha256[:16]>_<model>/`` keyed by the
    audio file's content hash, so renamed or moved copies reuse them and an
    edited file is separated again. Separation writes to a temporary folder
    that is moved into place when complete.
    """
    audio_path = str(audio_path)
    if not Path(audio_path).is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")
    folder = stem_dir(audio_path, cache_dir, model)
    hit = cached_stems(folder)
    if hit:
        return hit
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=folder.name + ".", dir=folder.parent))
    try:
        _run_demucs(audio_path, tmp, model)
        missing = [n for n in STEM_NAMES if not (tmp / f"{n}.wav").is_file()]
        if missing:
            raise RuntimeError(f"stem separation produced no {', '.join(missing)} stem(s)")
        (tmp / "done.json").write_text(json.dumps({"model": model, "source": Path(audio_path).name}),
                                       encoding="utf-8")
        if folder.exists():
            shutil.rmtree(folder)
        os.replace(tmp, folder)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return cached_stems(folder)
