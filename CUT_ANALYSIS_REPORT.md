# Why `--auto --hits` misses and adds cuts on Why20sec: analysis

- **Ground truth:** `presets/why20sec_perfect.yaml` on `input/Why20sec.mp3`, 47 cuts.
- **Candidate:** `--auto --hits kick,snare --subdivide 4 --hit-strength-percentile kick=15,snare=15`. On the current `drum-hits` branch it gives **56 cuts**, not 57; the 57 probably predates the competing-hit fix.

The tool is `tools/compare_cuts.py`. It runs both configurations through the real pipeline and compares cuts at their hit times (lead and offset removed), matched one to one within ±50 ms. Every row is measured from the audio, as described in the tool's docstring.

## Before: precision 0.554, recall 0.660, F1 0.602 (56 cuts, 31 matched, 25 extra, 16 missed)

### What separates EXTRA from MATCHED: grid position, and nothing else

| | DB | B | +1 | +2 | +3 |
|---|---|---|---|---|---|
| MATCHED (31) | 7 | 18 | 0 | 6 | 0 |
| EXTRA (25) | 0 | 0 | 9 | 0 | 16 |

All 25 useless cuts are on odd 16ths, and no matched cut is. The ground truth uses `--subdivide 2`, so it can only cut on 8ths.

None of the other measurements separates them; the EXTRA and MATCHED ranges overlap:

| | EXTRA | MATCHED |
|---|---|---|
| Full-drum onset | 0.24–0.55 | 0.25–0.65 |
| Kick band | −16.5 to +7.5 dB | −12 to +4.6 dB |
| Full-mix level | −16 to −2.3 dB | −19.4 to −2.3 dB |
| Local strength (Loc) | 0.65–1.32 | 0.53–1.50 |

Across all of Why20sec's kick/snare onsets, odd-16th hits are as strong as on-beat ones: median full-drum onset 0.33–0.35 at every position, kick band −4.7 to −6.4 dB on odd 16ths against −2.6 to −7.5 dB on beats. In this song, those hits are real; the edit simply doesn't cut on them.

### Why a position rule alone would hurt thug and daynight

Their 10/10 cut lists rely on odd 16ths: 19 of thug's 53 cuts and 27 of daynight's 48. So the deciding quantity is the grid step in seconds:

| Song | Tracked tempo | 16th step with `--subdivide 4` |
|---|---|---|
| Why20sec | 88.2 BPM | 0.170 s |
| thug | 68.2 BPM | 0.220 s |
| daynight | 68.2 BPM | 0.220 s |

Beat This! tracks Why20sec at half time (its pulse is about 176 BPM), so its "16ths" are really 8ths of the pulse: shots of 5 frames.

### What separates MISSED from rejected: not the drums

**16 truth cuts have no chosen-type drum hit:**
- 6 have no drums-stem onset at all within ±50 ms.
- 8 have only untyped onsets: kick band −9 to −20 dB, full-drum onset 0.22–0.27.
- 1 has only a hat (13.460).
- 1 has a kick below P15 on a sub point (1.800).

The truth preset is in effect "every 8th-note point whose full-mix level is at least −11.5 dB". All 16 have a mix level of −3.9 to −11.4 dB and cut on non-drum events.

**A mix-level fallback was tested and rejected.** The rule would be: also keep DB/B/+2 points without a hit when the mix is at least −11.5 dB. It would add 26 cuts to thug and 24 to daynight, so it fails the protected-songs condition. No drum-based rule can recover these 16, which caps `--hits` recall on this song at 31/47 = 0.66.

## Rule: `--min-grid-step SECONDS` (opt-in; since removed)

> The flag was removed in v0.1.0: no spacing rule that reduces cuts is kept. The analysis below is kept for reference.

In beats mode, if the subdivided grid step (median beat period ÷ `--subdivide`) is shorter than this, the subdivision drops to its largest divisor that respects it:

| Song | Effect at 0.2 s |
|---|---|
| Why20sec | 4 → 2 (0.170 s → 0.340 s) |
| thug | 4 kept (0.220 s) |
| daynight | 4 kept (0.220 s) |

`--debug` prints `Grid: --subdivide 4 -> 2 (step 0.340 s, --min-grid-step 0.2 s)`.

- **Not the `--hits` default:** it is neutral on thug and daynight, but the margin comes from three songs (0.17 vs 0.22 s). As a default it would silently change any other song tracked between about 70 and 88 BPM.
- **Not too sensitive:** every value from 0.18 to 0.21 s gives the same result.

## After: precision 1.000, recall 0.660, F1 0.795 (31 cuts, 31 matched, 0 extra, 16 missed)

| | Cuts | Matched | Extra | Missed | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|
| Before | 56 | 31 | 25 | 16 | 0.554 | 0.660 | 0.602 |
| After (`--min-grid-step 0.2`) | 31 | 31 | 0 | 16 | 1.000 | 0.660 | **0.795** |

**Protected songs:** thug and daynight with `--auto --hits kick,snare --subdivide 4 --min-grid-step 0.2` give cut lists identical to their baselines: 0 cuts changed. Without the flag nothing changes at all: all 7 recorded baselines are byte-identical, the 4 runs without `--hits` included.

## After: remaining MISSED (no chosen drum hit; see above)

```
MISSED (truth only): 16
   Time | Pos | Sec    | Hit    |   Kick |    Snr |    Hat |  DrOn |    Mix |   Loc | Note
------------------------------------------------------------------------------------------
  1.460 |   B | verse  |        |  -12.0 |  -10.1 |   -3.0 |  0.24 |   -9.8 |  0.60 | cand: no hit (+0 ms)
  1.800 |  +2 | verse  | K      |  -10.7 |   -9.0 |   -2.6 |  0.26 |   -9.3 |  0.57 | cand: weak hit (+0 ms)
  4.550 |  +2 | verse  |        |        |        |        |       |   -9.8 |       | cand: no hit (+0 ms)
  6.940 |   B | verse  |        |        |        |        |       |  -10.2 |       | cand: no hit (+0 ms)
  7.280 |  +2 | verse  |        |   -8.9 |  -11.7 |   -4.6 |  0.22 |   -9.9 |  0.56 | cand: no hit (+0 ms)
  9.680 |   B | verse  |        |   -2.4 |   -6.4 |  -10.3 |  0.26 |  -11.4 |  0.63 | cand: no hit (-0 ms)
 10.020 |  +2 | verse  |        |        |        |        |       |   -9.5 |       | cand: no hit (-0 ms)
 12.420 |   B | chorus |        |  -14.5 |   -6.3 |   -5.0 |  0.22 |   -6.5 |  0.48 | cand: no hit (+0 ms)
 12.770 |  +2 | chorus |        |  -15.0 |   -5.8 |   -5.2 |  0.26 |   -8.1 |  0.74 | cand: no hit (-0 ms)
 13.460 |  +2 | chorus | H      |  -15.5 |   -4.7 |   -2.4 |  0.36 |   -3.9 |  1.26 | cand: no hit (+0 ms)
 13.800 |  DB | chorus |        |        |        |        |       |   -8.4 |       | cand: no hit (+0 ms)
 15.520 |  +2 | chorus |        |  -19.9 |  -13.8 |   -6.9 |  0.27 |   -9.0 |  0.64 | cand: no hit (-0 ms)
 17.920 |   B | chorus |        |        |        |        |       |  -10.8 |       | cand: no hit (+0 ms)
 18.260 |  +2 | chorus |        |        |        |        |       |  -10.6 |       | cand: no hit (+0 ms)
 20.660 |   B | chorus |        |   -9.8 |  -10.5 |    2.8 |  0.27 |  -10.2 |  0.71 | cand: no hit (+0 ms)
 21.000 |  +2 | chorus |        |  -16.0 |   -6.6 |    4.1 |  0.27 |   -8.4 |  0.76 | cand: no hit (+0 ms)
```

## Render command

```bash
.venv/bin/python main.py --audio input/Why20sec.mp3 --clips-dir input --output output/why_hits_grid.mp4 --auto --hits kick,snare --subdivide 4 --hit-strength-percentile kick=15,snare=15 --min-grid-step 0.2
```
