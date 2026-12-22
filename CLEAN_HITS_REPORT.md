# Clean Hits Report

Branch `clean-hits`, from `real-hits`. Not pushed, not merged. I can't watch the videos, so nothing here says a song looks good.

| Step | Result |
|------|--------|
| 1 False kicks | Passed: the 8 still_feel cuts are gone, all its other cuts stay. One cut changes elsewhere (4raws20) |
| 2 Offbeat hat labelled as snare | Passed: the 8 melisse20 cuts are gone, the fill stays. No other song changes |

Both fixes are on by default. They correct labels in the classifier, so they apply wherever `--hits` is used. No spacing, grid or level setting changed.

## Cuts per song

Before = `real-hits` plain `--auto`. After = `clean-hits` plain `--auto`.

| Song | Before | Step 1 | Step 2 = after |
|------|---:|---:|---:|
| still_feel | 35 | 27 | **27** |
| melisse20 | 40 | 40 | **32** |
| 4raws20 | 20 | 19 | **19** |
| Don_t Like20 | 32 | 32 | 32 |
| stillloveyou | 6 | 6 | 6 |
| Deathwish20 | 23 | 23 | 23 |
| nyha20 | 21 | 21 | 21 |
| jessie | 34 | 34 | 34 |
| kaw | 70 | 70 | 70 |
| ICEGERGERT30 | 53 | 53 | 53 |
| DarkFanYe20 | 39 | 39 | 39 |
| Dracula20 | 40 | 40 | 40 |
| DEVILlie20 | 37 | 37 | 37 |
| wherewereyou20 | 31 | 31 | 31 |
| addiction20 | 29 | 29 | 29 |
| IVOXYGEN20 | 21 | 21 | 21 |
| Sleepwalker20 | 41 | 41 | 41 |
| Holla20sec | 12 | 12 | 12 |

The 15 songs with equal counts have identical cut times. All 7 good songs are among them.

With `--match-snares`: still_feel 30 (adds 0.502, 1.643, 2.789), melisse20 33 (adds 17.250), 4raws20 19.

## Every cut removed

No cut was added. "Rise" is how much the 30-150 Hz band rises at the hit.

| Song | Cut | Label before | Level (dB) | Reason |
|------|---:|---|---:|---|
| still_feel | 8.237 | K+H | -0.9 | false kick, rise 3.2 dB |
| still_feel | 9.947 | K+H | -2.1 | false kick, rise 3.3 dB |
| still_feel | 11.659 | K+H | -3.2 | false kick, rise 3.8 dB |
| still_feel | 12.231 | K+H | -2.5 | false kick, rise 4.1 dB |
| still_feel | 13.381 | K+H | -3.3 | false kick, rise 3.7 dB |
| still_feel | 13.944 | K+H | -1.7 | false kick, rise 4.7 dB |
| still_feel | 17.955 | K+H | -2.8 | false kick, rise 4.1 dB |
| still_feel | 19.664 | K+H | -2.9 | false kick, rise 3.3 dB |
| 4raws20 | 7.651 | K+H | -4.8 | false kick, rise 4.9 dB; 3.7 dB from the song's hats, 12.7 dB from its kicks |
| melisse20 | 8.766 | S | -0.7 | the hat sound: 1.8 dB from hats, 5.0 from K+S |
| melisse20 | 9.358 | S | -0.4 | 1.6 / 4.9 |
| melisse20 | 9.953 | S | -1.5 | 1.8 / 5.2 |
| melisse20 | 11.732 | S | 0.4 | 2.4 / 5.6 |
| melisse20 | 14.112 | S | 0.1 | 1.9 / 5.2 |
| melisse20 | 14.713 | S | -0.9 | 2.1 / 5.1 |
| melisse20 | 15.897 | S | -1.6 | 1.7 / 5.3 |
| melisse20 | 24.221 | S | -0.7 | 2.7 / 5.8, so it is the same sound |

still_feel after 8 s goes from 29 cuts to 21.

## Step 1: false kicks

**Over all kick cuts there is no clear empty space.** The rises run 4.7, 4.9, 5.3, 5.8, 6.7, 6.7, 7.5 dB and on. One limit for every kick would also be wrong: still_feel 7.645 rises only 4.3 dB, less than one of the hats (4.7), but it is a real kick (4.3 dB from the song's kicks, 10.9 from its hats).

**Among kicks labelled together with a hat (`K+H`) there is one.** Loud `K+H` hits rise 3.2-4.9 dB (8 in still_feel, 1 in 4raws20) or at least 9.4 dB. Nothing lies between.

**The rule.** A hit with a hat and no snare counts as a kick only when its low band rises at least 7 dB, the middle of that space. Kicks without a hat, and `K+S` hits, keep the 3 dB limit.

The empty space holds for hits loud enough to get a cut. Quiet `K+H` hits (below about -5.5 dB) fill it, so in `--mode beats`, which has no level limit, a quiet kick under a hat can lose its kick label.

Number of kick cuts and their low-band rise (dB), before the fix:

| Song | K+H | K | K+S |
|------|---|---|---|
| Don_t Like20 | 7: 9.6-59.4 | 6: 10.7-61.7 | 4: 9.2-37.5 |
| stillloveyou | - | 1: 9.2-9.2 | 5: 21.7-53.5 |
| Deathwish20 | 5: 53.6-62.2 | 6: 55.7-62.3 | 11: 54.8-62.9 |
| 4raws20 | 8: 4.9-29.2 | - | 12: 3.2-16.0 |
| still_feel | 9: 3.2-48.9 | 13: 4.3-65.5 | 10: 41.2-53.2 |
| nyha20 | - | 12: 3.4-69.7 | 9: 58.8-70.8 |
| jessie | - | 16: 48.5-71.3 | 15: 55.4-72.5 |
| kaw | 2: 49.6-54.7 | 39: 45.4-63.4 | 25: 46.6-63.0 |
| melisse20 | - | 16: 5.3-55.7 | 14: 26.7-49.9 |
| ICEGERGERT30 | 34: 52.1-65.0 | 2: 59.6-62.6 | - |
| DarkFanYe20 | 17: 14.8-45.9 | 11: 25.5-55.4 | - |
| Dracula20 | 9: 43.9-59.3 | 10: 41.5-70.3 | 20: 41.0-61.2 |
| DEVILlie20 | 20: 16.0-64.5 | - | 1: 44.8-44.8 |
| wherewereyou20 | 13: 66.4-75.1 | 1: 67.1-67.1 | 17: 59.2-70.9 |
| addiction20 | - | 15: 49.9-62.8 | 14: 42.9-64.6 |
| IVOXYGEN20 | 7: 56.8-65.8 | 1: 61.8-61.8 | 8: 33.6-41.3 |
| Sleepwalker20 | - | 1: 30.3-30.3 | 38: 43.9-71.9 |
| Holla20sec | - | 11: 50.6-69.8 | 1: 53.3-53.3 |

All kick cuts that rise less than 10 dB:

| Rise | Song | Cut | Label | Level (dB) |
|---:|------|---:|---|---:|
| 3.2 | still_feel | 8.237 | K+H | -0.9 |
| 3.2 | 4raws20 | 21.403 | K+S | 0.8 |
| 3.3 | still_feel | 19.664 | K+H | -2.9 |
| 3.3 | still_feel | 9.947 | K+H | -2.1 |
| 3.4 | nyha20 | 14.896 | K | -4.6 |
| 3.7 | still_feel | 13.381 | K+H | -3.3 |
| 3.8 | still_feel | 11.659 | K+H | -3.2 |
| 3.9 | 4raws20 | 19.740 | K+S | -1.3 |
| 4.1 | still_feel | 12.231 | K+H | -2.5 |
| 4.1 | still_feel | 17.955 | K+H | -2.8 |
| 4.3 | still_feel | 7.645 | K | -0.5 |
| 4.7 | still_feel | 13.944 | K+H | -1.7 |
| 4.9 | 4raws20 | 7.651 | K+H | -4.8 |
| 5.3 | melisse20 | 17.398 | K | -1.2 |
| 5.8 | melisse20 | 7.869 | K | -1.2 |
| 6.7 | melisse20 | 7.567 | K | -1.2 |
| 6.7 | 4raws20 | 18.074 | K+S | 0.0 |
| 7.5 | 4raws20 | 6.432 | K+S | -1.2 |
| 7.6 | 4raws20 | 16.402 | K+S | -1.7 |
| 9.2 | Don_t Like20 | 6.409 | K+S | -2.4 |
| 9.2 | stillloveyou | 16.707 | K | -1.4 |
| 9.5 | 4raws20 | 14.736 | K+S | -0.2 |
| 9.6 | Don_t Like20 | 5.062 | K+H | -3.7 |
| 9.6 | 4raws20 | 15.572 | K+H | -3.4 |

## Step 2: offbeat hat labelled as snare

**Method.** The sound distance from `REAL_HITS_REPORT.md`: spectrum shape from 200 Hz to 16 kHz over the first 70 ms, level removed, median of the 3 nearest hits. "Margin" is how much closer a hit is to the song's hats than to its `K+S` backbeat.

| S-only cuts | to hats | to K+S | Margin |
|-------------|---:|---:|---:|
| melisse20, the 8 removed | 1.6-2.7 | 4.9-5.8 | +3.1 to +3.6 |
| melisse20 fill, 16.939 and 17.096 | 4.7-4.8 | 3.1-3.2 | -1.5 to -1.6 |
| Sleepwalker20 3.576 / 3.437 | 2.5 / 3.9 | 3.1 / 5.0 | +0.6 / +1.1 |
| Don_t Like20, 12-hit roll | 3.4-3.9 | 4.3-4.8 | +0.4 to +1.0 |
| Don_t Like20 4.615, 8.240, 11.871 | 4.4-5.8 | 5.2-7.1 | +0.7 to +1.3 |
| jessie 20.643 / 22.555 / 23.191 | 3.6 / 3.5 / 3.5 | 5.2 / 7.9 / 7.2 | +1.6 / +4.4 / +3.7 |
| still_feel, 3 claps | 5.6-6.1 | 2.9-5.3 | -0.8 to -2.7 |
| Deathwish20 16.896, Dracula20 20.695 | 7.3, 10.7 | 4.5, 9.1 | -2.7, -1.6 |
| kaw, IVOXYGEN20, DEVILlie20 | 9.4-15.2 | 1.4-5.4 | -4.3 to -13.4 |
| ICEGERGERT30, DarkFanYe20 | 11.1-20.3 | no K+S | never relabelled |

**The rule.** An S-only hit becomes a hat when it is within 3.0 dB of the song's hats and at least 2 dB closer to them than to the `K+S` backbeat.
- 3.0 dB lies between the offbeat hats (up to 2.7) and the next cut that passes the margin (3.5, jessie).
- 2 dB lies between Sleepwalker20 3.576 (0.6), the only other cut within 3.0 dB of the hats, and the offbeat hats (from 3.1).
- Songs with fewer than 3 hats or 3 `K+S` hits are left alone.

Position is not used. It agrees for 7 of the 8 removed hits (0.48-0.50 of the way between two kicks); 15.897 is at 0.16.

## Still unsolved

1. **jessie 20.643, 22.555 and 23.191** may be the same problem: S-only, halfway between two kicks, and closer to the hats than to the backbeat. They are 3.5-3.6 dB from the hats, just outside the limit, so they still get cuts. Worth checking when you watch jessie.
2. **Thin support.** The step 2 rule removes cuts in one song only, and the step 1 rule in two. The limits sit in real gaps, but a new song could fall close to them.
3. **melisse20 now has a 1.33 s stretch without a cut,** from 15.610 to 16.939, just before the fill. 15.897 was the only cut in it.
4. **`--match-snares` still adds melisse20 17.250.** It belongs to the fill, not to the offbeat sound. The flag stays off by default.
5. Not touched: clips looping visibly before a late first cut (Deathwish20, stillloveyou), and stillloveyou's 808 kicks, which need `--detect-808`.

## Checks

- Tests: 642 passed (631 before, 11 new). The baseline fixtures are untouched.
- The 3 `*_perfect` presets: cut lists identical to `main`, checked by running them.
- Previews in `output/review2/`, all with `--preview --seed 42`: `C/still_feel`, `C/melisse20`, `C/4raws20`, `D/still_feel`. All debug output is in `output/review2/debug_all.txt`. No older render was deleted.
- `tools/check_cut_timing.py` finds every cut in the 4 videos within 1 frame, and no unexpected cuts.
