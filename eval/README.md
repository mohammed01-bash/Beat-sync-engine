# Cut-time evaluation

`eval/run_eval.py` scores engine configurations against hand-annotated cut times
with `mir_eval.onset.f_measure` (default match window ±50 ms) and prints a
comparison table.

## Annotation format

One file per song: `eval/annotations/<song>.txt`.

```
# status: reviewed               (or: baseline, needs manual review)
# audio: input/<song>.mp3        (relative to the repo root; optional)
# any other comment
0.718
1.066  snare
1.414
```

- One cut time per line in seconds, optionally followed by a label (ignored by the scores).
- Lines starting with `#` are comments; `# key: value` comments (one-word key) are metadata.
  `status` and `audio` are used. Blank lines are ignored; times are sorted on load.
- Audio is found from the `audio:` header, else `--audio-dir` (default `input/`) + `<song>.<ext>`
  (`.mp3 .wav .flac .m4a .ogg .aac`). Audio is never committed.

A file whose status starts with `baseline` was made by the engine and only measures
agreement with that configuration. Review it by listening (e.g. with `--click`), fix the
times, and set `# status: reviewed`.

## Running

```
.venv/bin/python eval/run_eval.py                                  # all songs, eval/configs.yaml
.venv/bin/python eval/run_eval.py --songs Why20sec --config "tight=--mode spikes --min-interval 0.2"
.venv/bin/python eval/run_eval.py --only-config --config "a=--auto" --config "b=--auto --style fast"
.venv/bin/python eval/run_eval.py --write-baseline <song> --from-config preset-why20sec   # new baseline file
```

`eval/configs.yaml` maps a config name to CLI flags (any `main.py` options). Configs whose
optional AI packages are missing are shown as skipped. Columns: F-measure, precision,
recall, reference count, estimated count, matched pairs and the mean |offset| of matches (ms).
