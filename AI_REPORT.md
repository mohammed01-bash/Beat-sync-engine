# Overnight Report 2: AI analysis, `--auto`, evaluation

Branch: `overnight/ai-analysis`, created from `overnight/roadmap-1-4`. Every step was pushed, `main` was not touched, there were no force-pushes, and no media or model files were committed.

**Tests: 360 passed** (`.venv/bin/pytest -q`, about 33 s). There were 242 at the start, so 118 are new. The suite runs without any AI package: models are mocked (`tests/ai_fakes.py`, fake modules in `sys.modules`), and no test downloads weights.

| Step | Commit(s) |
|------|-----------|
| 0 requirements | `Add requirements.txt and optional requirements-ai.txt (CPU torch)` |
| 1 + 2 stems, beat tracking | `Add --stems/--analyze-on (Demucs) and --beat-tracker/--cut-on with downbeats in debug and markers` |
| 3 sections | `Add --sections (allin1 or librosa novelty fallback) with section markers in all export formats` |
| 4 vocals | `Add --avoid-vocals [shift\|strict] and --vocal-shift-max: move cuts into word gaps on the vocals stem` |
| 5 auto | `Add --auto/--style ...`, `--auto: a user --start-bpm seeds tracking ...`, `--auto measures the analyzed stem ...` |
| 6 eval | `Add eval/: annotation format, run_eval.py ...` |

**Deviation from the rules:** steps 1 and 2 ended up in one commit. They share the same new code in `main.py` and `audio_analyzer.py`, and I didn't split it before committing. All tests passed before that commit.

**CLAUDE.md conflicts:** none.
- No attribution text anywhere.
- All Python and test runs used `.venv/bin/python` / `.venv/bin/pytest`.
- `spec.md` checkboxes were updated per step (AI 0–6).
- Because CLAUDE.md requires `.venv`, the AI packages are installed *into* `.venv`. To prove the tool works without them, I ran the CLI with an import hook that blocks `torch`, `demucs`, `beat_this`, `madmom` and `allin1`. Results:
  - `--preset … --auto --sections --dry-run --export-markers` exits 0, without loading any AI module.
  - `--analyze-on drums`, `--beat-tracker beatthis`, `--beat-tracker madmom` and `--section-method allin1` each exit 1 with: `Error: --stems needs the optional package 'torch' (No module named 'torch'); install the optional AI dependencies with: .venv/bin/pip install -r requirements-ai.txt`.

---

## Install

```bash
# core (librosa, soundfile, numpy, tqdm, PyYAML, mir_eval, pytest) + ffmpeg on PATH
.venv/bin/pip install -r requirements.txt

# optional AI (CPU-only torch via the PyTorch CPU index, demucs, Beat This!)
.venv/bin/pip install -r requirements-ai.txt

# optional madmom (fastest tracker; preferred by --auto). The PyPI release doesn't build on
# Python 3.12, the git version does:
.venv/bin/pip install cython mido
.venv/bin/pip install --no-build-isolation --no-deps "madmom @ git+https://github.com/CPJKU/madmom"
```

**Installed in `.venv` tonight:**

| Package | Version / notes |
|---------|-----------------|
| torch | 2.15.0+cpu |
| torchaudio | 2.11.1+cpu |
| demucs | 4.1.0 |
| beat-this | 1.1.0 |
| madmom | 0.17.dev0 (git) |
| mir_eval | 0.8.2 |

numpy, librosa and scipy were not changed by these installs.

**Model weights** go to `~/.cache/torch/hub/checkpoints` (htdemucs, `beat_this-final0.ckpt`) and are downloaded on first use. **Stems** are cached in `.cache/stems/`, which is git-ignored.

**allin1 is BLOCKED.** It needs `natten`:
- `natten` 0.21 on PyPI is source-only for this torch version, and its build had spent over 30 minutes fetching build dependencies when I stopped it.
- Current `natten` also no longer has the `natten1dav` API that allin1 1.1 imports.

I stopped the build and uninstalled the half-installed allin1. `--sections` (method `auto`) falls back to the librosa method, so nothing depends on allin1. A broken or half-installed package now counts as "not installed" (`src.ai.available` catches any import-time crash).

---

## What was done

### Step 0: requirements
`requirements.txt` holds the core packages, plus `mir_eval` for eval and `pytest`. `requirements-ai.txt` holds CPU torch, torchaudio, demucs and Beat This!.

AI code lives in `src/ai/` and imports its packages lazily through `src.ai.require()`. A missing package raises `MissingDependencyError`, a `RuntimeError` that the CLI prints as `Error: …` with exit code 1.

### Step 1: stems (`--stems`, `--stems-dir`, `--analyze-on {mix,drums,bass,vocals}`)

**Separation and cache**
- Demucs `htdemucs` runs in-process on the CPU. Audio is read with librosa and written with soundfile, so torchaudio's audio backends aren't needed.
- Stems are cached in `.cache/stems/<sha256[:16]>_htdemucs/{drums,bass,other,vocals}.wav`, keyed by a hash of the file's contents. A renamed copy reuses the cache; an edited file is separated again.
- Separation writes into a temporary folder and is moved into place only when all four stems exist, so a crash never leaves a half-finished cache.
- First run on Why20sec took 137 s, including the model download. After that, runs read the cached stems.

**`--analyze-on <stem>`** (implies `--stems`)
- Onsets, beats, levels and bass all come from the stem. Duration still comes from the mix.
- **Design decision:** the stem is scaled so its peak equals the mix's peak. Without that, the drums stem produced 0 cuts, because every hit was below the default −4 dBFS gate.
- **Known limitation:** even after peak-matching, a drums stem has a wider dynamic range than a mastered mix. With default gates, spikes on the Why20sec drums stem keeps only 5 cuts. Pass `--min-level-db -10` (36 cuts), or use `--auto`, which picks the gate from the stem's own levels (−14.3 dB).
- **Kick test:** a synthetic test buries kicks under a loud pad. Spikes on the drums stem find all 4 kicks; spikes on the mix miss some.

### Step 2: beat tracking (`--beat-tracker {librosa,beatthis,madmom}`, `--cut-on {beats,downbeats}`)

**Trackers**
- **Beat This!** uses `Audio2Beats` with the `final0` checkpoint on CPU, without DBN post-processing.
- **madmom** uses its RNN downbeat processor and DBN tracker, with 3 or 4 beats per bar.
- Both return beats and downbeats, which replace librosa's tracker in beats and drops mode.
- **librosa has no downbeat tracker,** so downbeats are estimated as every 4th beat. The phase is the one whose beats carry the most onset plus bass energy. This estimate runs only with `--debug`/`--dry-run`/`--export-markers` or `--cut-on downbeats`.

**Where downbeats show up**
- The debug table has a new `Bar` column (`1` = on a downbeat).
- `--dry-run` prints a `Downbeats (N, tracker): …` line.
- `--export-markers` writes green `Bar 001…` markers in CSV/EDL/FCPXML/JSON. These sit at the musical time, before `--beat-offset`.

**`--cut-on downbeats`:** cuts only on downbeats. `--beat-step` then counts bars, and the gates and offset apply as usual.

**On Why20sec**

| Tracker | BPM | Time | Notes |
|---------|-----|------|-------|
| madmom | 176.5 | 3.7 s | Its downbeats match the librosa estimate within about 20 ms |
| Beat This! | 88.2 (half-time) | 58 s | Time includes the checkpoint download |
| librosa (default) | 117.5 | — | A 3:2 error; with `--start-bpm 175` it tracks 172.3 |

### Step 3: sections (`--sections`, `--section-method {auto,allin1,librosa}`)

**librosa fallback (the only path in use while allin1 is blocked)**
- **Boundaries:** where the music changes, using chroma, MFCC and loudness, with sections at least 6 s apart. Each boundary is snapped to the nearest downbeat, or else the nearest beat.
- **Labels:**
  - `drop`: the section is at least half covered by a bass drop (the drops-mode detector) and is at least median loudness.
  - `intro` / `outro`: first or last section, 6 dB or more below the loudest section.
  - `chorus`: within 2 dB of the loudest section.
  - `verse`: everything else.
- **Export:** sections appear in all `--export-markers` formats as yellow span markers, e.g. `Chorus (section 2)`. The CSV gains a **`label` column**, which is the one format change: extra column at the end, and the existing columns are unchanged.
- **Results:**
  - Why20sec, via the CLI with the preset (boundary snapped to a downbeat): `0.00–11.41 verse, 11.41–21.51 drop`, about 6 s. Called directly without beats, the boundary sits at 11.08 and the second section is labelled `chorus`, because a slightly smaller share of it lies in the bass drop.
  - jesss1min: `intro / drop / chorus / outro`.

**allin1 path:** coded and tested with a fake `allin1` module. Its own labels are kept, and sections over a bass drop are relabelled `drop`. Not run for real (blocked, see Install).

### Step 4: vocal-aware cuts (`--avoid-vocals [shift|strict]`, `--vocal-shift-max 0.08`)

**Finding the gaps.** Singing activity is measured on the vocals stem by energy, in 10 ms frames.
- The first plain version (above a −50 dBFS floor and within 30 dB of the stem's loud level) marked Why20sec as 97% active: its vocals are near-continuous, and word gaps are dips, not silence.
- So a frame also counts as a gap when it is at least **8 dB below the local peak** (±0.25 s).
- Blips under 30 ms are ignored, and silences under 40 ms are treated as part of the word.

**Moving cuts.** A cut that lands on singing moves to the nearest point at least 10 ms inside a gap, within `--vocal-shift-max`.
- A move may never cross a neighbouring cut, and may not break `--min-interval` (unless the original cut already did).
- `shift` keeps a cut it can't move; `strict` drops it.
- The debug table shows `yes (vocal gap +0.040)` or `no (on vocals)`, and a summary line is printed.
- The bare flag means `shift`. `--avoid-vocals off` lets you switch off a preset's value.

**Whisper word timestamps were not added.** It's another large model, and the energy method already works on the stem.

**On Why20sec** (preset settings, 50 cuts, singing active 89% of the song): 6 cuts shifted, 10 already clear, and 34 kept in `shift` mode or dropped in `strict` mode (16 cuts remain).

### Step 5: `--auto`, `--style {fast,medium,smooth}`

Prints a `Setting | Value | Why` table and sets the following. Each one only applies when you haven't set it on the command line or in a preset:

- **Beat tracker:** the best one installed (madmom, then Beat This!, then librosa).
  - Decision: librosa's 3:2 lock on Why20sec (117.5 instead of ~176) can't be repaired by a half/double check, so a neural tracker is preferred.
  - With librosa only, the table warns to check the tempo.
- **Tempo** (`--start-bpm`), with a half/double check:
  - At 90 BPM or above: if the weaker of the alternating beats has less than 0.6 of the stronger beats' onset strength, the pulse is halved.
  - Below 90 BPM: the tempo is doubled if the half-beats are at least 0.6 as strong as the beats.
- **Mode:** `drops` if a bass drop is detected (not for `smooth`); otherwise `spikes` (fast) or `beats` (medium/smooth).
- **`--min-level-db`:** the 30th, 40th or 50th percentile (fast/medium/smooth) of the song's own hit levels.
- **`--min-interval`:** 0.45, 0.9 or 1.9 × the beat period (left unset in drops mode, which has its own section defaults).
- **`--beat-step`:** 1, 1 or 2 in beats mode.

**Precedence.** Options you type, and anything a preset sets, are detected and never changed. Their table rows show your value and say `set by you`. `--min-interval 0` stays 0.

**Your tempo is trusted.** If you set `--start-bpm`, it seeds the tracker and skips the half/double check, so the derived spacing follows your tempo. This fixed a bug where the preset's 175 BPM still produced a `min-interval` based on 117.5 BPM.

**With `--analyze-on <stem>`,** `--auto` measures the peak-matched stem, the same signal the analyzer will use.

### Step 6: evaluation (`eval/`)
- **Annotations:** `eval/annotations/<song>.txt` holds one time in seconds per line, with an optional label. `# status:` and `# audio:` comment lines are metadata. Format details are in `eval/README.md`.
- **Configs:** `eval/configs.yaml` maps a name to CLI flags (10 configs).
- **Runner:** `eval/run_eval.py` runs each config through the real CLI pipeline (`main.run_analysis`, in dry-run mode).
  - It scores the cuts with `mir_eval.onset.f_measure` (±50 ms) and also reports the matched count and mean |offset|.
  - It prints a table sorted by F, plus mean F per config when there are several songs.
  - Configs that can't run show `skipped: <reason>`.
  - Extras: `--config NAME=ARGS`, `--only-config`, `--songs`, and `--write-baseline SONG --from-config NAME` to generate an annotation.
- **Sample annotation:** `eval/annotations/Why20sec.txt` contains the 50 cuts from `presets/why20sec.yaml`, with the header `# status: baseline, needs manual review`. The runner prints a reminder whenever it scores against a baseline.

---

## Eval results on Why20sec

The reference is the preset's own cuts, which are **not reviewed by a human**. These scores show how close each configuration comes to the current best preset, not to the truth. The preset's cuts include `--beat-offset -0.06`, which explains part of the ~25–35 ms mean offset for the other configs.

```
Cut-time evaluation (mir_eval onset F-measure, +/-50 ms window)
Song           Config                      F      P      R  Ref  Est  Hit  |dt| ms
----------------------------------------------------------------------------------
Why20sec       preset-why20sec         1.000  1.000  1.000   50   50   50      0.3   (librosa, the reference itself)
Why20sec       madmom-preset-gates     0.891  0.882  0.900   50   51   45     24.6
Why20sec       auto-preset             0.889  0.898  0.880   50   49   44     24.6   (--preset ... --auto)
Why20sec       madmom-beats            0.761  0.683  0.860   50   63   43     34.9
Why20sec       auto-fast               0.726  0.651  0.820   50   63   41     35.5
Why20sec       auto-medium             0.724  0.691  0.760   50   55   38     35.4
Why20sec       auto-smooth             0.500  0.944  0.340   50   18   17     36.6
Why20sec       beatthis-beats          0.268  0.344  0.220   50   32   11     42.5
Why20sec       drums-spikes            0.116  0.139  0.100   50   36    5     27.4
Why20sec       librosa-beats           0.065  0.070  0.060   50   43    3     39.1
Why20sec       librosa-spikes          0.026  0.036  0.020   50   28    1     48.8
```

**Reading it: librosa vs AI vs `--auto`**
- **librosa:** with default settings (no preset) it scores 0.07, because it tracks the wrong tempo (117.5). The hand-tuned preset fixes that with `start-bpm 175`.
- **AI analysis:** madmom gets close to the preset with no tempo hint at all: F = 0.76 on its own, and 0.89 with the preset's level gate and offset.
- **Beat This!:** scores low (0.27) only because it reports the half-time pulse (88 BPM), so it marks every other beat.
- **`--auto`:** without any tuning, `--auto` (medium or fast) reaches 0.72–0.73. `smooth` is high-precision but low-recall by design (every 2nd beat). Adding `--auto` on top of the preset gives 0.89, because it switches to madmom while keeping your values.
- **drums-spikes:** scores low because spikes on the drums stem follow the actual drum hits rather than the beat grid the preset cuts on. That is expected against this reference.

Reproduce with `.venv/bin/python eval/run_eval.py --config "auto-preset=--preset presets/why20sec.yaml --auto"`.

---

## Try each feature on Why20sec

Everything below is analysis-only: no video is rendered. The first stems or Beat This! run downloads a model.

```bash
# Step 1: stems + analysis on a stem (stems cached in .cache/stems/)
.venv/bin/python main.py --audio input/Why20sec.mp3 --stems --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --mode spikes --analyze-on drums --min-level-db -10 --min-interval 0.15 --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --mode spikes --analyze-on drums --min-level-db -10 --min-interval 0.15 --click output/why_drums_click.wav

# Step 2: neural beats/downbeats; cut on downbeats; downbeats in the debug table and markers
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --beat-tracker madmom --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --beat-tracker beatthis --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --beat-tracker madmom --cut-on downbeats --dry-run --export-markers output/why_bars

# Step 3: sections, exported as markers
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --sections --dry-run --export-markers output/why_sections

# Step 4: vocal-aware cuts
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --avoid-vocals --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --avoid-vocals strict --vocal-shift-max 0.12 --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --avoid-vocals strict --click output/why_vocal_click.wav

# Step 5: --auto (table of chosen values); your flags and presets win
.venv/bin/python main.py --audio input/Why20sec.mp3 --auto --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --auto --style fast --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --auto --style smooth --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --auto --min-interval 0 --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --auto --beat-tracker librosa --dry-run   # librosa-only path

# Step 6: evaluation
.venv/bin/python eval/run_eval.py
.venv/bin/python eval/run_eval.py --songs Why20sec --only-config --config "mine=--auto --style fast" --config "preset=--preset presets/why20sec.yaml"
```

---

## Unfinished / to review

1. **Annotation review:** `eval/annotations/Why20sec.txt` is a baseline that needs listening and correction. Play `--click` output against it, then set `# status: reviewed`. The scores above only become meaningful after that, and more annotated songs would help.
2. **allin1 is blocked** (natten, see Install). The librosa section fallback is a heuristic, and its labels (especially chorus vs verse) are rough.
3. **Whisper word timestamps** were not implemented; vocal gaps are energy-based only.
4. **Tempo without a neural tracker:** the librosa-only `--auto` can still lock onto a 3:2 tempo. The table warns about it; fix it by setting `--start-bpm`.
5. **Beat This! half-time:** on this song it reports the half-time pulse (88 BPM). I didn't add automatic doubling for Beat This!, because the half/double check judged its beats to be a real pulse.
6. **Stems and default gates:** stems have more dynamic range than a mastered mix, so pass `--min-level-db` or use `--auto` when analyzing on a stem.
7. **Not rendered:** no full video was rendered. Proxies and rendering were not exercised tonight; their unit tests still pass.
8. **Commits:** steps 1 and 2 share one commit (see the top of this report).
