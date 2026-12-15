# Adaptive cut selection and placement: report

Branch `adaptive-gate`. Beat detection is unchanged: Beat This! beats plus subdivision. Only two things are new: which detected points become cuts, and where those cuts land. Every new option is opt-in, and the output of `presets/why20sec_perfect.yaml` is byte-identical to before. `tests/test_perfect_preset_regression.py` checks that (48 segments, 47 cuts, same times).

## What `--auto` turns on

| Setting | Value | Effect |
|---|---|---|
| `--beat-tracker` | `beatthis` | Neural beats and downbeats (falls back to the best installed tracker) |
| `--gate-source` | `drums` | Level and Onset of every candidate measured on the Demucs drums stem (falls back to the mix without Demucs) |
| `--gate` | `relative` | Per-song strength percentiles; main beats and sub points get separate thresholds |
| `--density` | `auto` | Section energy picks every 2nd beat, beats only, or beats + sub points |
| `--snap-to-onset` | `40` | Kept cuts move to the strongest drum-stem hit within ±40 ms |
| `--lead-frames` | `2` | Each cut lands 2 output frames before its hit |

Explicit flags and presets always win, for example `--lead-frames 3`, `--beat-offset -0.02` or `--gate-source mix`. With `--density auto`, `--auto` also picks beats mode and sets `beat_step` to 1, because the step would otherwise count sub points. With the relative gate it leaves `--min-level-db` unset, though an explicit value still applies as an absolute floor.

## Method

- **Runs:** `--auto --dry-run --debug` on `input/Why20sec.mp3` and `input/thug.mp3`, scored with `tools/adaptive_report.py`. The tool reads kept cuts from the debug table with `intended_from_debug` from `tools/check_cut_timing.py`. From each cut's `Lead` and `Snap` columns it recovers the hit time (before the lead) and the grid time (before the snap).
- **Drum hits:** peak-picked percussive onsets of the drums stem, using the same detector as `--snap-to-onset`. A cut has no drum hit when no onset lies within ±20 ms of its hit time.
- **Reference:** the cuts of `presets/why20sec_perfect.yaml` with its `--beat-offset -0.05` removed, so they are grid times. They are matched one to one within ±30 ms against the auto grid times. This measures selection: did auto pick the same points?
- **Final times:** the same matching on final times, where auto has snap and lead and the perfect preset has its −50 ms offset. This mixes selection and placement.

## Results with the defaults (`--auto`)

| | Why20sec | thug |
|---|---|---|
| Tempo (Beat This!) | 88.2 BPM | 68.2 BPM |
| Cuts | **47** (17 on sub points); the perfect preset has 47 | 46 (18 on sub points) |
| No drum hit within ±20 ms (before lead) | 8: 4.550, 6.940, 10.020, 13.800, 15.520, 17.920, 20.320, 21.000 | 0 |
| Relative-gate thresholds | main P0: ≥ 0.364 (32/32 kept); sub P45: ≥ 0.423 (17/31 kept) | main P0, median floor: ≥ 0.385 (28/33); sub P45: ≥ 0.679 (18/32) |
| Agreement with the perfect preset, selection | 44 matched, precision 0.94, recall 0.94, F 0.94 | n/a |
| Agreement with the perfect preset, final times | precision 0.77, recall 0.77, F 0.77 | n/a |

Cuts per section (`--density auto`, librosa sections):

| Song | Section | Label | Rel. energy | Density | Cuts |
|---|---|---|---|---|---|
| Why20sec | 0.00–11.06 | verse | −0.2 dB | high: beats + sub points | 24 |
| Why20sec | 11.06–21.51 | chorus | +0.0 dB | high: beats + sub points | 23 |
| thug | 0.00–29.19 | drop | +0.0 dB | high: beats + sub points | 46 |

Both clips are short and evenly loud, so no low or normal section appears. Thug's drumless intro (about 0–4.5 s) is shorter than the 6 s minimum section length, so the density step can't isolate it. The gate's median floor handles it instead (see below).

**Where Why20sec differs from the perfect preset (selection):**
- **Missed:** 3 cuts.
  - **0.08 s:** `--auto`'s `min-interval` (0.306 s) drops a cut 0.08 s after the start. The perfect preset keeps it as a 1-frame first shot.
  - **18.26 s:** a sub point the drums stem plays quietly (strength 0.357).
  - **21.34 s:** the last beat, too close to the end under that `min-interval`.
- **Extra:** 3 cuts, at 1.11, 19.64 and 20.32 s. These are sub points that are loud on the drums stem but quiet in the mix, where the perfect preset's absolute mix gate (−11.5 dB) rejected them.
- **No drum hit:** the 8 cuts without a hit are beats the drums stem doesn't play within ±20 ms. The perfect preset has 13 such cuts on its own grid times.

## Tuning the gate percentile

**The spec as written.** The request was one `--gate-percentile` (default 40) applied to both main beats and sub points. I implemented that first, with strength = 0.5·onset + 0.5·level (−60..0 dB):

| P (shared) | 0 | 10 | 20 | 30 | 40 | 50 | 60 |
|---|---|---|---|---|---|---|---|
| Why20sec cuts | 61 | 54 | 48 | 42 | 36 | 30 | 24 |
| F vs perfect (selection) | 0.83 | 0.81 | 0.76 | 0.74 | 0.70 | 0.62 | 0.56 |

The best shared value was P0, which is no gate at all. The reason is that the perfect preset keeps all 32 main beats and only 15 of 31 sub points. Any shared percentile drops real beats (P40 dropped 13 of the 32), so one number can't express that edit.

**What I changed:**
- **Strength formula:** 0.25·onset + 0.75·level, with level mapped over −30..0 dBFS on the gate source. On the drums stem, level separates the kept sub points from the dropped ones much better than onset does. In the offline comparison, 0.5/0.5 reaches F 0.91 at best and level-weighted reaches 0.96.
- **Two percentiles:**
  - `--gate-percentile P`, default **45**, for sub points: they must be clearly stronger than typical sub points.
  - `--gate-main-percentile`, default **0**, for main beats.

  Both thresholds are still computed per group and printed in `--debug`.
- **Median floor:** every threshold is at least half its group's median strength. At P0 the main-beat gate would otherwise keep beats with no drum on them. In thug, 4 intro beats (1.6–4.3 s, drums around −24 dB, strength 0.13–0.17 against a median of about 0.8) and the silent last beat became cuts. My no-hit metric didn't flag them, because snapping put them on tiny onsets. The floor drops exactly those 5 and changes nothing on Why20sec, whose weakest beat (0.364) is above half its median.

**Final sweep** of `--gate-percentile` (sub points), with main P0 and the median floor:

| P (sub points) | Why20sec cuts | no hit | precision | recall | F | thug cuts (sub) | thug no hit |
|---|---|---|---|---|---|---|---|
| 0 | 61 | 11 | 0.74 | 0.96 | 0.83 | 56 (28) | 0 |
| 20 | 55 | 10 | 0.82 | 0.96 | 0.88 | 53 (25) | 0 |
| 35 | 50 | 8 | 0.88 | 0.94 | 0.91 | 49 (21) | 0 |
| 40 | 49 | 8 | 0.90 | 0.94 | 0.92 | 47 (19) | 0 |
| **45** | **47** | **8** | **0.94** | **0.94** | **0.94** | **46 (18)** | **0** |
| 50 | 46 | 8 | 0.93 | 0.91 | 0.92 | 44 (16) | 0 |
| 55 | 44 | 7 | 0.93 | 0.87 | 0.90 | 42 (14) | 0 |

P45 is the best value and sits in the middle of a flat plateau (F 0.92–0.94 from P40 to P50), so it isn't a lucky spike. Thug has no cut without a drum hit at any percentile, so the percentile only sets its density. At P45 that is 46 cuts in 29 s, about one every 0.63 s.

## Lead frames: 2, 3 or 4

The lead is applied in whole renderer frames (`round(t·fps) − N`) after the snap and any `--beat-offset`, never onto the start or the previous cut. Numbers are at 30 fps:

| Song | Lead | Frames applied | Cut ahead of nearest drum hit, median (min..max) | Final times vs perfect, F |
|---|---|---|---|---|
| Why20sec | 2 | 2 on every cut | 66.8 ms (13.2..200.4) | 0.77 |
| Why20sec | 3 | 3 on every cut | 100.2 ms (46.2..233.4) | 0.04 |
| Why20sec | 4 | 4 on every cut | 133.3 ms (79.2..266.4) | 0.00 |
| thug | 2 | 2 on every cut | 66.6 ms (66.2..67.1) | n/a |
| thug | 3 | 3 on every cut | 100.0 ms (99.5..100.5) | n/a |
| thug | 4 | 4 on every cut | 133.4 ms (132.9..133.8) | n/a |

The hand-tuned perfect preset cuts a median of 52 ms (about 1.5 frames) before the drum hit. Lead 2 (67 ms) is the closest match, so it stays the default. Leads 3 and 4 put the cut 100–133 ms early, which no longer matches the reference timing. That doesn't settle how they look, so compare the renders below. The wide min/max on Why20sec comes from cuts the snap didn't move, because no hit was within 40 ms. On thug every cut snapped, so the lead is exact.

## Caveats

- **One reference song.** The tuning reference is Why20sec, a single 21 s clip. Thug has no hand-made reference, so for thug "not hurting" means no cuts without a drum hit and a plausible density.
- **What "no hit" counts.** The ±20 ms test counts any detected onset on the drums stem, including weak ones. That's why the drumless intro beats needed the median floor rather than showing up in that metric.
- **`--auto`'s `min-interval`.** It is 0.9 × beat period / 2 and is responsible for 2 of the 3 missed cuts (the near-start and near-end cuts). Passing `--min-interval 0` restores them.

## Render commands

```bash
.venv/bin/python main.py --audio input/Why20sec.mp3 --clips-dir input --output output/why_auto.mp4 --auto
.venv/bin/python main.py --audio input/thug.mp3 --clips-dir input --output output/thug_auto.mp4 --auto
.venv/bin/python main.py --audio input/Why20sec.mp3 --clips-dir input --output output/why_auto_lead4.mp4 --auto --lead-frames 4
.venv/bin/python main.py --audio input/thug.mp3 --clips-dir input --output output/thug_auto_lead4.mp4 --auto --lead-frames 4
```

To check a render's timing, add `--debug > run.txt` to the command, then run `.venv/bin/python tools/check_cut_timing.py OUT.mp4 --debug-log run.txt`.
