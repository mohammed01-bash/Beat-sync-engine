"""Compare cut-time configurations against hand-annotated cuts (mir_eval F-measure).

Usage (from the repo root):
    .venv/bin/python eval/run_eval.py                       # all annotations, configs from eval/configs.yaml
    .venv/bin/python eval/run_eval.py --songs Why20sec --config "mine=--mode spikes --min-interval 0.2"
    .venv/bin/python eval/run_eval.py --write-baseline Why20sec --from-config preset-why20sec

Annotation format: see eval/README.md.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_WINDOW = 0.05
AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac")
BASELINE_STATUS = "baseline, needs manual review"


@dataclass
class Annotation:
    song: str
    times: list[float]
    labels: list[str]
    meta: dict = field(default_factory=dict)
    path: Path | None = None


def parse_annotation(text: str, song: str = "", path: Path | None = None) -> Annotation:
    """Parse ``<time_s> [label]`` lines; ``# key: value`` header lines become ``meta``.

    Blank lines and other ``#`` comments are ignored; times are sorted.
    Raises ``ValueError`` (with the line number) on a bad or negative time.
    """
    rows, meta = [], {}
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if ":" in body:
                key, value = body.split(":", 1)
                if key.strip() and " " not in key.strip():
                    meta.setdefault(key.strip().lower(), value.strip())
            continue
        parts = line.split(None, 1)
        try:
            t = float(parts[0])
        except ValueError:
            raise ValueError(f"{path or song}: line {n}: not a time in seconds: {parts[0]!r}") from None
        if not t >= 0 or t != t:
            raise ValueError(f"{path or song}: line {n}: time must be >= 0, got {parts[0]}")
        rows.append((t, parts[1].strip() if len(parts) > 1 else ""))
    rows.sort(key=lambda r: r[0])
    return Annotation(song, [r[0] for r in rows], [r[1] for r in rows], meta, path)


def load_annotations(folder: Path, songs: list[str] | None = None) -> list[Annotation]:
    files = sorted(Path(folder).glob("*.txt"))
    if songs:
        files = [f for f in files if f.stem in songs]
        missing = set(songs) - {f.stem for f in files}
        if missing:
            raise FileNotFoundError(f"no annotation for: {', '.join(sorted(missing))} in {folder}")
    return [parse_annotation(f.read_text(encoding="utf-8"), f.stem, f) for f in files]


def find_audio(ann: Annotation, audio_dir: Path) -> Path:
    """``# audio:`` header (relative to the repo root) wins, else ``<audio_dir>/<song>.<ext>``."""
    if ann.meta.get("audio"):
        p = Path(ann.meta["audio"])
        p = p if p.is_absolute() else ROOT / p
        if p.is_file():
            return p
    for ext in AUDIO_EXTS:
        p = Path(audio_dir) / f"{ann.song}{ext}"
        if p.is_file():
            return p
    raise FileNotFoundError(f"audio for {ann.song!r} not found (header audio: or {audio_dir}/{ann.song}.*)")


def score(reference: list[float], estimated: list[float], window: float = DEFAULT_WINDOW) -> dict:
    """mir_eval onset F-measure/precision/recall plus matched count and mean |offset| (ms)."""
    import mir_eval
    import numpy as np

    ref = np.asarray(sorted(reference), dtype=float)
    est = np.asarray(sorted(estimated), dtype=float)
    if ref.size == 0 or est.size == 0:
        f = p = r = 0.0
        matches = []
    else:
        f, p, r = mir_eval.onset.f_measure(ref, est, window=window)
        matches = mir_eval.util.match_events(ref, est, window)
    offsets = [abs(est[j] - ref[i]) for i, j in matches]
    return {"f": float(f), "p": float(p), "r": float(r), "n_ref": int(ref.size), "n_est": int(est.size),
            "matched": len(matches), "mean_offset_ms": 1000 * float(np.mean(offsets)) if offsets else None}


def parse_config(spec: str) -> tuple[str, list[str]]:
    """``NAME=ARGS`` (shell-quoted CLI flags) -> ``(name, argv)``."""
    if "=" not in spec:
        raise ValueError(f"config must look like NAME=ARGS, got {spec!r}")
    name, args = spec.split("=", 1)
    if not name.strip():
        raise ValueError(f"config name missing in {spec!r}")
    return name.strip(), shlex.split(args)


def load_configs(path: Path) -> list[tuple[str, list[str]]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping of name: CLI flags")
    return [(str(k), shlex.split(str(v or ""))) for k, v in data.items()]


def cut_times(audio: Path, argv: list[str]) -> list[float]:
    """Interior cut times of one configuration (``main.run_analysis``, output silenced)."""
    import main as cli

    args = cli.parse_args(list(argv) + ["--audio", str(audio), "--dry-run"])
    with contextlib.redirect_stdout(io.StringIO()):
        analysis = cli.run_analysis(args, log=lambda *a, **k: None)
    return [float(t) for t in analysis["cut_points"][1:-1]]


def evaluate(annotations: list[Annotation], configs: list[tuple[str, list[str]]], audio_dir: Path,
             window: float = DEFAULT_WINDOW, runner=None, progress=print) -> list[dict]:
    """One row per (song, config): scores, or ``error`` when the config could not run."""
    runner = runner or cut_times
    rows = []
    for ann in annotations:
        audio = find_audio(ann, audio_dir)
        for name, argv in configs:
            progress(f"  {ann.song}: {name} ...")
            try:
                est = runner(audio, argv)
            except SystemExit:
                rows.append({"song": ann.song, "config": name, "error": "invalid flags"})
                continue
            except Exception as exc:  # one failing back-end must not stop the comparison
                msg = str(exc).split(";")[0] or type(exc).__name__
                rows.append({"song": ann.song, "config": name, "error": msg[:80]})
                continue
            rows.append({"song": ann.song, "config": name, **score(ann.times, est, window)})
    return rows


def format_table(rows: list[dict], window: float = DEFAULT_WINDOW) -> str:
    """Per-song rows sorted by F-measure, then the mean F per config when there are several songs."""
    head = f"{'Song':<14} {'Config':<22} {'F':>6} {'P':>6} {'R':>6} {'Ref':>4} {'Est':>4} {'Hit':>4} {'|dt| ms':>8}"
    lines = [f"Cut-time evaluation (mir_eval onset F-measure, +/-{window * 1000:.0f} ms window)", head,
             "-" * len(head)]
    for song in dict.fromkeys(r["song"] for r in rows):
        group = [r for r in rows if r["song"] == song]
        group.sort(key=lambda r: -r.get("f", -1.0))
        for r in group:
            if "error" in r:
                lines.append(f"{song:<14} {r['config']:<22} skipped: {r['error']}")
                continue
            dt = "-" if r["mean_offset_ms"] is None else f"{r['mean_offset_ms']:.1f}"
            lines.append(f"{song:<14} {r['config']:<22} {r['f']:6.3f} {r['p']:6.3f} {r['r']:6.3f} "
                         f"{r['n_ref']:4d} {r['n_est']:4d} {r['matched']:4d} {dt:>8}")
    songs = {r["song"] for r in rows}
    if len(songs) > 1:
        lines += ["", "Mean F over songs:"]
        for cfg in dict.fromkeys(r["config"] for r in rows):
            fs = [r["f"] for r in rows if r["config"] == cfg and "f" in r]
            if fs:
                lines.append(f"  {cfg:<22} {sum(fs) / len(fs):.3f} ({len(fs)} songs)")
    return "\n".join(lines)


def write_baseline(song: str, audio: Path, name: str, argv: list[str], out: Path, runner=None) -> Path:
    """Write ``out`` from one configuration's cuts, marked as an unreviewed baseline."""
    times = (runner or cut_times)(audio, argv)
    try:
        audio_rel = audio.resolve().relative_to(ROOT)
    except ValueError:
        audio_rel = audio
    header = [
        f"# status: {BASELINE_STATUS}",
        f"# audio: {audio_rel.as_posix()}",
        f"# source: config '{name}' ({' '.join(argv) or 'defaults'}), {len(times)} cuts",
        "# Edit by hand: one cut time in seconds per line, optional label after it.",
        "# When reviewed, change the status line to: status: reviewed",
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(header + [f"{t:.3f}" for t in times]) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description="Evaluate cut-time configurations against annotations.")
    p.add_argument("--annotations", type=Path, default=here / "annotations", help="Annotation folder.")
    p.add_argument("--audio-dir", type=Path, default=ROOT / "input", help="Where <song>.<ext> audio lives.")
    p.add_argument("--songs", nargs="+", help="Only these annotation names (file stems).")
    p.add_argument("--configs", type=Path, default=here / "configs.yaml",
                   help="YAML mapping name: CLI flags (default: eval/configs.yaml).")
    p.add_argument("--config", action="append", default=[], metavar="NAME=ARGS",
                   help="Extra/replacement config, e.g. 'tight=--mode spikes --min-interval 0.2' "
                        "(repeatable; with --only-config, the YAML file is ignored).")
    p.add_argument("--only-config", action="store_true", help="Use only the --config entries.")
    p.add_argument("--window", type=float, default=DEFAULT_WINDOW, help="Match window, seconds (default 0.05).")
    p.add_argument("--write-baseline", metavar="SONG", help="Write eval/annotations/SONG.txt from a config.")
    p.add_argument("--from-config", metavar="NAME", help="Config used by --write-baseline.")
    p.add_argument("--force", action="store_true", help="Let --write-baseline overwrite an annotation.")
    a = p.parse_args(argv)
    if not a.window > 0:
        p.error("--window must be > 0")
    try:
        import mir_eval  # noqa: F401
    except ImportError:
        print("Error: eval needs mir_eval: .venv/bin/pip install -r requirements.txt", file=sys.stderr)
        return 1

    configs = [] if a.only_config else load_configs(a.configs) if a.configs.is_file() else []
    try:
        extra = [parse_config(c) for c in a.config]
    except ValueError as exc:
        p.error(str(exc))
    names = {n for n, _ in extra}
    configs = [c for c in configs if c[0] not in names] + extra
    if not configs:
        p.error("no configurations (eval/configs.yaml missing and no --config given)")

    if a.write_baseline:
        chosen = dict(configs).get(a.from_config)
        if chosen is None:
            p.error(f"--from-config must name one of: {', '.join(n for n, _ in configs)}")
        out = a.annotations / f"{a.write_baseline}.txt"
        if out.exists() and not a.force:
            p.error(f"{out} exists (use --force to overwrite a hand annotation)")
        stub = Annotation(a.write_baseline, [], [], {})
        audio = find_audio(stub, a.audio_dir)
        print(f"Wrote {write_baseline(a.write_baseline, audio, a.from_config, chosen, out)}")
        return 0

    annotations = load_annotations(a.annotations, a.songs)
    if not annotations:
        p.error(f"no annotations in {a.annotations}")
    for ann in annotations:
        if ann.meta.get("status", "").startswith("baseline"):
            print(f"Note: {ann.song} is a '{ann.meta['status']}' annotation (machine-made); "
                  f"scores measure agreement with it, not ground truth.")
    rows = evaluate(annotations, configs, a.audio_dir, a.window, progress=lambda m: print(m, file=sys.stderr))
    print(format_table(rows, a.window))
    return 0


if __name__ == "__main__":
    sys.exit(main())
