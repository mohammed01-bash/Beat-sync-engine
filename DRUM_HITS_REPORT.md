# Drum-type hits (`--hits`): report

Branch `drum-hits`, started from `adaptive-gate` and tagged `before-drum-hits`. Beat detection, subdivision, rendering and every default are unchanged. `tests/test_baselines.py` checks that without `--hits` four runs stay byte-identical to the outputs recorded before this work (`tests/fixtures/baselines/`):

- `presets/why20sec_perfect.yaml` on Why20sec
- `--auto` on Why20sec, thug and daynight

## Classifier

`--drum-classifier bands`, the default and currently the only choice, lives in `src/drum_hits.py`. It works on the Demucs drums stem, reusing the `.cache/stems` cache.

- **Onsets:** the same peak-picked percussive onsets `--snap-to-onset` uses (hop 128, about 3 ms).
- **Bands:** for each onset and each band (low 30–150 Hz, mid 150 Hz–2 kHz, noise 2–6 kHz, high > 6 kHz), it measures the peak level 0–40 ms after the onset and the rise over the 30 ms before it.
- **Per-song thresholds:** a band counts as hit when its level is within 12 dB of that band's 90th percentile over all of the song's onsets and it rose by at least 3 dB.
- **Rules:**
  - **Kick:** the low band is hit.
  - **Snare (claps included):** the mid band is hit, plus a noise burst: the noise band is hit and within 6 dB of the song's loud noise hits.
  - **Hat:** the high band is hit and the onset isn't a snare.
- **Combos:** an onset can be K+H, K+S and so on.

**Calibration.** On daynight, kicks reach the mid band as loudly as snares do, but sit 8–9 dB lower in the noise band. Thug's gap there is about 27 dB. A looser first version labelled almost every daynight kick K+S, and requiring a quiet mid band for hats hid every K+H. Both rules were fixed and tested on synthetic kick/snare/hat tracks: each type separately, K+H together, and the same decisions at a 26 dB lower level.

Onsets per type in each song's drums stem (a K+S onset counts once for kick and once for snare):

| Song | Onsets | Kick | Snare | Hat | Untyped |
|---|---|---|---|---|---|
| Why20sec | 210 | 96 | 41 | 58 | 90 |
| thug | 126 | 40 | 13 | 95 | 18 |
| daynight | 51 | 35 | 13 | 5 | 3 |

**What I couldn't verify.** I have no hand-made drum annotations, so these labels aren't checked against ground truth. Check them by ear: `--click run.wav` now puts a 300 Hz click on kick cuts, 1 kHz on snares and 5 kHz on hats (2 kHz on other cuts). Two results to listen for in particular:
- **thug:** every kick also counts as a hat (K+H). Its hats play every 8th note, so that is plausible, but a bright kick could also cause it.
- **Why20sec:** has many K+H and K+S combos.

**ADTOF / model classifier: not added.** ADTOF isn't on PyPI. `pip install git+https://github.com/MZehren/ADTOF` also pulls two more GitHub-only packages (tapcorrect, and madmom from git) and TensorFlow ≥ 2.13, whose CPU wheel is 635 MB. That would sit next to the project's PyTorch. In a throwaway venv, the install hadn't finished downloading TensorFlow after 15 minutes. It doesn't meet "installs cleanly via pip on CPU", so `--drum-classifier` only offers `bands`.

## How `--hits` selects and places cuts

1. Grid points (beats plus `--subdivide` / `--density` sub points) go through the usual gates. In beats mode that means `--min-level-db` and `--min-energy` when set.
2. A point survives only if a hit of a chosen type lies within ±40 ms of it (±`--snap-to-onset` ms when that is set). Otherwise the reason is `no hit`.
3. `--hit-strength-percentile` (`P`, or per type like `kick=30,snare=10`, default 0) removes a type's weak hits before step 2.
4. After spacing, each kept cut snaps to the strongest chosen hit in its window, using the same snap logic, which never adds, removes or reorders cuts. `--beat-offset` and `--lead-frames` then apply as before.
5. With `--auto`, `--hits` replaces the relative gate (`gate absolute`, no level gate). Everything else `--auto` sets stays the same, and explicit flags still win. `--auto` without `--hits` is unchanged.

`--debug` adds a `Hit` column, showing the types near every candidate (`K`, `S`, `H`, `K+S`, ...), and a summary line like `Hits (bands, drums stem): onsets K 96, S 41, H 58, untyped 90; chosen K+S within +/-40 ms: 105 hits; cuts K 30, S 2`.

## Fix: competing hits, downbeats, consistent Hit column

The first version matched hits per grid point independently, which caused three problems:

- **Hit column disagreed with the filter.** The column listed every onset in the window, but the filter only counted hits above `--hit-strength-percentile`. With `kick=15,snare=15` on Why20sec, the downbeats at 2.840, 5.580 and 11.060 and the beats at 0.760, 11.740 and 13.120 showed a K but were dropped as `no hit`. Their kicks measure −9.7 to −12 dB on the kick band against a P15 threshold of −9.65 dB. They are crash-heavy K+H hits with a softer low end, so the broadband Onset column calls them strong.
- **Hits were shared.** Two grid points could share one hit, and the loser became a cut on its grid time with no hit of its own.
- **0.080 was dropped.** That downbeat fell within `--min-interval` (0.153 s under `--auto --subdivide 4`) of the song start.

**The new rules:**

- **Percentile scope:** the percentile thins out inserted sub points only. Beats and downbeats take any chosen-type hit.
- **One hit, one cut:** each hit goes to one point. Priority is downbeat, then beat, then sub point, then the closest. Losers are dropped as `hit taken`.
- **Spacing:** keeps the stronger hit, and never drops a downbeat for the gap to the start or end of the song.
- **Hit column:** uses the same decision as the filter. A lower-case letter (`k`) means that type is present but below the percentile, and the row is dropped as `weak hit`.

**Effect on the recorded baselines:** none. All seven are byte-identical: the four runs without `--hits`, thug and daynight with `--auto --hits kick,snare --subdivide 4`, and `presets/daynight_perfect.yaml`. Why20sec with `--auto --hits kick,snare --subdivide 4 --hit-strength-percentile kick=15,snare=15` gives 56 cuts, and all seven of the disputed rows are kept.

## Evaluation

Precision and recall compare selections: kept cuts at their grid times against the perfect preset's cuts with its −50 ms offset removed, matched one to one within ±30 ms. The perfect preset has 47 cuts.

### Why20sec

| Run | `--hits` | Cuts | Matched | Precision | Recall | F |
|---|---|---|---|---|---|---|
| `--auto` (no `--hits`, baseline) | – | 47 | 44 | 0.94 | 0.94 | 0.94 |
| `--auto` | kick | 29 | 29 | 1.00 | 0.62 | 0.76 |
| `--auto` | kick,snare | 30 | 30 | 1.00 | 0.64 | 0.78 |
| `--auto` | all | 31 | 31 | 1.00 | 0.66 | 0.79 |
| perfect preset + `--hits` | kick | 31 | 31 | 1.00 | 0.66 | 0.79 |
| perfect preset + `--hits` | kick,snare | 32 | 32 | 1.00 | 0.68 | 0.81 |
| perfect preset + `--hits` | all | 33 | 33 | 1.00 | 0.70 | 0.82 |
| `--auto --subdivide 4` | kick | 54 | 30 | 0.56 | 0.64 | 0.59 |
| `--auto --subdivide 4` | kick,snare | 56 | 31 | 0.55 | 0.66 | 0.60 |

Labels of the `--auto --hits all` cuts: K+H 13, K+S 10, K+S+H 4, K 2, S 1, H 1.

- **Precision 1.00:** every `--hits` cut is one the perfect preset also makes, so `--hits` acts as a strict filter.
- **Lower recall:** the perfect preset also cuts on about 15 beats and 8th notes where the drums stem has no classified hit within ±40 ms. Several of those are the cuts without a drum hit that the adaptive report already flagged.
- **`--subdivide 4`:** adds 16th-note kicks the perfect preset doesn't use, so precision drops to 0.55.

### thug and daynight (counts)

| Song | `--hits` | Cuts | Labels of the kept cuts |
|---|---|---|---|
| thug | (baseline `--auto`) | 46 | – |
| thug | kick | 21 | K+H 21 |
| thug | kick,snare | 34 | K+H 21, S 13 |
| thug | all | 54 | K+H 21, S 13, H 20 |
| thug | kick, `--subdivide 4` | 40 | all 40 kicks |
| thug | kick,snare, `--subdivide 4` | 53 | K 40, S 13 |
| daynight | (baseline `--auto`) | 42 | – |
| daynight | kick | 8 | K 7, K+H 1 |
| daynight | kick,snare | 21 | K 7, K+H 1, S 13 |
| daynight | all | 21 | K 7, K+H 1, S 13 (its 5 hat onsets miss the grid) |
| daynight | kick, `--subdivide 4` | 35 | all 35 kicks |
| daynight | kick,snare, `--subdivide 4` | 48 | K 35, S 13 |

**Daynight kicks.** Beat This! tracks daynight at 68 BPM, and most of its kicks are syncopated 16th notes about 0.2 s off the beat/8th-note grid. On that grid only 8 of its 35 kicks get a cut. Adding `--subdivide 4` puts a grid point near every hit, and then every classified kick and snare gets a cut: 35 of 35 kicks on daynight, 40 of 40 on thug. Every snare already lands on the grid. For syncopated songs, use `--hits kick --subdivide 4`.

## Render commands

```bash
.venv/bin/python main.py --audio input/Why20sec.mp3 --clips-dir input --output output/why_kick.mp4 --auto --hits kick
.venv/bin/python main.py --audio input/Why20sec.mp3 --clips-dir input --output output/why_kick_snare.mp4 --auto --hits kick,snare
.venv/bin/python main.py --audio input/thug.mp3 --clips-dir input --output output/thug_kick.mp4 --auto --hits kick
.venv/bin/python main.py --audio input/thug.mp3 --clips-dir input --output output/thug_kick_snare.mp4 --auto --hits kick,snare
.venv/bin/python main.py --audio input/daynight.mp3 --clips-dir input --output output/daynight_kick.mp4 --auto --hits kick
.venv/bin/python main.py --audio input/daynight.mp3 --clips-dir input --output output/daynight_kick_snare.mp4 --auto --hits kick,snare
```

To check the classification by ear, run the same command with `--dry-run --click output/NAME_clicks.wav` and leave out `--clips-dir` and `--output`.
