# Last Hits Report

Branch `last-hits`, from `clean-hits`. Not pushed, not merged. I can't watch the videos, so nothing here says a song looks good.

| Step | Default | Result |
|------|---------|--------|
| 1 Claps on by default | on with `--auto` in spikes mode | As expected: still_feel +3, melisse20 +1, nothing else |
| 2 Missed roll at the still_feel drop | on | It is a kick roll. 3 cuts added; no other song changes |
| 3 jessie offbeat hats, `--strict-snares` | off | Removes 22.555 and 23.191. The data does not support removing 20.643 |
| 4 808 kicks, `--cut-808` | off | stillloveyou goes from 6 to 39 cuts, without the beat grid |

## Cuts per song

Before = `clean-hits` plain `--auto`. After = `last-hits` plain `--auto`.

| Song | Before | Step 1 | Step 2 = after | With an opt-in flag |
|------|---:|---:|---:|---|
| still_feel | 27 | 30 | **33** | |
| melisse20 | 32 | 33 | **33** | |
| jessie | 34 | 34 | 34 | 32 (`--strict-snares`) |
| stillloveyou | 6 | 6 | 6 | 39 (`--cut-808`) |
| Deathwish20 | 23 | 23 | 23 | 47 (`--cut-808`) |
| nyha20 | 21 | 21 | 21 | 67 (`--cut-808`) |
| kaw | 70 | 70 | 70 | 140 (`--cut-808`) |
| Don_t Like20 | 32 | 32 | 32 | |
| 4raws20 | 19 | 19 | 19 | |
| ICEGERGERT30 | 53 | 53 | 53 | |
| DarkFanYe20 | 39 | 39 | 39 | |
| Dracula20 | 40 | 40 | 40 | |
| DEVILlie20 | 37 | 37 | 37 | |
| wherewereyou20 | 31 | 31 | 31 | |
| addiction20 | 29 | 29 | 29 | |
| IVOXYGEN20 | 21 | 21 | 21 | |
| Sleepwalker20 | 41 | 41 | 41 | |
| Holla20sec | 12 | 12 | 12 | |

The 16 songs with equal counts have identical cut times. The step 1 column comes from the labels in the final run (`S*` = step 1), not from a separate run.

## Every default cut added

None was removed.

| Song | Cut | Label | Level (dB) | Reason |
|------|---:|---|---:|---|
| still_feel | 0.502 | S* | -6.9 | step 1: matches the song's claps |
| still_feel | 1.643 | S* | -6.2 | step 1 |
| still_feel | 2.789 | S* | -6.0 | step 1 |
| still_feel | 7.523 | K | -0.7 | step 2: roll, mid band rises 17.1 dB |
| still_feel | 7.796 | K | -0.5 | step 2: roll, 21.8 dB |
| still_feel | 7.941 | K | -0.7 | step 2: roll, 18.9 dB |
| melisse20 | 17.250 | S* | -0.1 | step 1: part of the fill |

## Step 2: the still_feel drop

**It is a kick roll.** The drop now has cuts at 7.375, 7.523, 7.645, 7.796 and 7.941. The five hits are 0.12-0.15 s apart. In the drums stem:
- The low end (30-150 Hz) jumps 65 dB at the first hit, then stays within a few dB of full level through all five. It can't rise again, so the kick check failed.
- The kick's knock (150-500 Hz) falls about 20 dB after each hit and comes back 17-22 dB on the next one.
- The bass stem is near silent until about 8.1 s, so this is not bass movement.

**Between 6.3 and 7.3 there is no loud drum hit.** The kick at 6.304 fades out by about 6.7. The only drum onset after it is a hat at 6.893, at -24 dB. The bass stem is silent (below -50 dB). The full mix has a bright sound at about 6.70, but it is not in the drums or bass stem. So the beat around 6.87 gets no cut.

**The rule.** A hit with no label counts as a kick when its low band is loud but not rising, its mid band (150 Hz-2 kHz) is within 12 dB of the song's loud hits, and that band rises at least 12 dB.

| Hits | Mid-band rise (dB) | Mid level (dB) |
|------|---:|---:|
| still_feel roll, 3 hits | 17.1 to 21.8 | -4.4 to -6.1 |
| still_feel 10.461 | 6.1 | -19.2 |
| still_feel 9.323 and 9.903 | no drum onset there at all | |
| nyha20 10.971, 11.981, 12.968 and 6 like them | -4.7 to -0.7 | -23 to -31 |
| stillloveyou 12.608 | 5.6 | -1.5 |
| Other loud unlabelled hits in 21 songs, bass still sounding | at most 6.3 | |

12 dB is the middle of the empty space between 6.3 and 17.1. In 21 songs, at any level, only the 3 roll hits meet the rule.

## Step 3: jessie

An S-only hit already becomes a hat when it is within 3.0 dB of the song's hats and at least 2 dB closer to them than to the `K+S` backbeat. `--strict-snares` replaces the 3.0 dB with the song's own spread: 90% of its hats are at least that close to the other hats. The 2 dB margin stays.

| S-only hit | to hats | Margin | The song's hat spread | `--strict-snares` |
|-----|---:|---:|---:|---|
| jessie 22.555 | 3.5 | +4.4 | 3.8 | removed (S, -4.6 dB) |
| jessie 23.191 | 3.5 | +3.7 | 3.8 | removed (S, -2.2 dB) |
| jessie 20.643 | 3.6 | +1.6 | 3.8 | stays: margin too small |
| Don_t Like20 roll | 3.4-3.9 | +0.4 to +1.0 | 5.0 | stays |
| Don_t Like20 4.615 | 5.8 | +1.3 | 5.0 | stays |
| Sleepwalker20 3.576 | 2.5 | +0.6 | 4.4 | stays |
| Sleepwalker20 3.437 | 3.9 | +1.1 | 4.4 | stays |

20.643 looks like the same sound as 23.191 in its band levels. Removing it would need a margin limit between 1.3 and 1.6 dB, too close to real snares to be safe. The flag changes no other song.

## Step 4: 808 kicks without the grid

**How it works.** `--cut-808` looks for attacks in the bass stem itself and gives each struck 808 a cut at its own time. The beat grid is not used. The -5 dB limit applies to the 808's level in the bass stem. An 808 from 40 ms before to 120 ms after a loud drum hit is that hit's low end and gets no second cut.

**Struck or sliding.** A struck 808 has a click: the bass stem's 150-500 Hz band jumps. On stillloveyou:

| Bass-stem event | Click (dB) |
|---|---:|
| 33 struck 808s | 14.8 to 39.0 |
| The end of the song, 29.292 (-13.6 dB, too quiet) | 13.4 |
| Bleed from the drum hit at 14.61 | 11.9 |
| All other slides and swells | at most 9.0 |

The limit is 13 dB, the middle of 11.9 and 14.8. At 20.80-20.91 the pitch slides up and back while the click stays at 5.7-8.6 dB: no cut.

**Timing.** The 808 attacks sit a median 12 ms before the nearest drum onset, usually a quiet hat. Where they coincide, both stems agree within about one frame.

**What it can't do.** A melodic note change that is struck again also has a click. On stillloveyou about a third of the accepted 808s change pitch, and they get cuts like the others. The flag can't tell a kick from a struck bass note.

**The same flag on other songs:**

| Song | Cuts without | Cuts with | Effect |
|------|---:|---:|---|
| Deathwish20 | 23 | 47 | 24 bass notes added; 52 more are under the -5 dB limit |
| nyha20 | 21 | 67 | 46 added, including 25 before the first drum cut |
| kaw | 70 | 140 | 70 added: a bass line running beside real drum kicks |

These songs have real drum kicks, so there the flag cuts on the bass line as well. That is why it stays off by default.

Cuts added by `--cut-808` in those songs (all `K808`):

- Deathwish20: 15.412, 16.541, 17.412, 17.792, 18.538, 18.913, 19.278, 19.415, 19.786, 20.541, 20.913, 21.409, 21.792, 22.538, 22.773, 22.915, 23.415, 23.792, 24.535, 24.918, 25.411, 25.789, 26.535, 26.912
- nyha20: 0.270, 0.520, 0.769, 1.144, 1.521, 1.895, 2.270, 2.519, 2.772, 3.146, 3.521, 3.895, 4.273, 4.522, 4.772, 5.146, 5.521, 5.895, 6.272, 6.522, 6.772, 7.146, 7.520, 7.895, 8.272, 8.771, 9.146, 9.520, 9.895, 10.269, 10.519, 11.140, 11.511, 12.510, 13.140, 13.514, 14.513, 15.140, 15.514, 16.512, 17.139, 17.514, 18.512, 19.139, 19.514, 19.891
- kaw: 0.096, 0.589, 1.213, 1.579, 1.951, 2.325, 2.578, 3.187, 3.564, 4.061, 4.557, 5.172, 5.547, 6.542, 7.158, 7.535, 8.028, 8.522, 9.140, 9.514, 9.898, 10.507, 11.125, 11.500, 11.996, 12.490, 13.108, 13.482, 13.874, 14.475, 15.093, 15.465, 15.961, 16.393, 17.078, 17.456, 17.821, 19.061, 19.432, 19.926, 20.425, 21.420, 21.795, 22.407, 23.026, 23.400, 23.905, 24.393, 25.014, 25.382, 26.990, 27.861, 28.360, 28.979, 29.347, 30.958, 31.333, 31.829, 32.943, 33.315, 33.686, 34.310, 35.297, 35.797, 36.293, 36.911, 37.286, 38.896, 39.265, 39.761

## Still unsolved

1. **still_feel around 6.9 s:** no cut between 6.238 and 7.375. The only drum sound there is a hat at -24 dB. If this is one of the beats you miss, it is not in the drums or bass stem.
2. **jessie 20.643** still gets a cut, even with `--strict-snares`.
3. **`--cut-808` cuts on struck melodic notes too,** and its limits come from one song. stillloveyou has 33 `K808` cuts plus its 6 drum cuts, which can be as little as 0.13 s apart (12.307 and 12.434).
4. **stillloveyou has no cut from 21.029 to 24.616:** the bass stem has no struck 808 there. Before the first cut at 12.307 one clip loops, with visible jumps at 5.93 and 11.87 s.
5. **Thin support:** the roll rule adds cuts in one song only. Its empty space is wide (6.3 to 17.1 dB).

## Checks

- Tests: 664 passed (642 before). The full suite ran on every step's commit. The baseline fixtures are untouched.
- Step 4 has a second commit: comparing the cut lists showed that an 808 rejected as too quiet could still give its kick label to a loud hat next to it. That is fixed and has a test.
- The 3 `*_perfect` presets: cut lists identical to `main`, checked by running them.
- Previews in `output/review3/`, all with `--preview --seed 42`: `E/still_feel`, `E/melisse20`, `F/jessie`, `G/stillloveyou`. All debug output is in `output/review3/debug_all.txt`. No older render was deleted.
- Every planned cut is within 1 frame in the 4 videos (`tools/check_cut_timing.py`). The only unexpected jumps are the two clip loops in stillloveyou.

## Appendix: every 808 candidate in stillloveyou

`same note` = less than 90 ms after a struck 808, usually the same attack seen twice. Pitch is measured before → after; values near three times the note are its third harmonic.

| Attack | Level (dB) | Click (dB) | Low end (dB) | Pitch (Hz) | Decision |
|---:|---:|---:|---:|---|---|
| 12.373 | -2.3 | 38.4 | -1.5 | 50 → 49 | 808 |
| 12.365 | -1.6 | 38.8 | -1.5 |  | same note |
| 12.408 | -1.6 | 5.1 | -1.5 |  | same note |
| 12.449 | -1.6 | -1.8 | -1.5 | 51 → 50 | slide or swell |
| 12.751 | -5.0 | 3.7 | -2.5 | 50 → 50 | slide or swell |
| 12.881 | -2.1 | 29.4 | -6.4 | 49 → 149 | 808 |
| 12.870 | -2.1 | 31.8 | -6.4 |  | same note |
| 12.884 | -2.1 | 33.2 | -6.4 |  | same note |
| 13.291 | -22.2 | -1.5 | -0.8 | 50 → 67 | slide or swell |
| 13.398 | -1.2 | 39.0 | -0.5 | 50 → 74 | 808 |
| 13.389 | -1.2 | 36.2 | -0.5 |  | same note |
| 13.392 | -1.2 | 35.1 | -0.5 |  | same note |
| 13.450 | -1.9 | 3.5 | -0.5 |  | same note |
| 13.781 | -1.1 | 35.2 | -2.8 | 74 → 75 | 808 |
| 13.778 | -1.1 | 34.3 | -2.5 |  | same note |
| 13.784 | -1.1 | 31.4 | -2.5 |  | same note |
| 13.819 | -2.0 | 4.3 | -2.5 |  | same note |
| 13.851 | -4.1 | 0.5 | -2.5 | 77 → 75 | slide or swell |
| 14.164 | -1.2 | 34.4 | -11.3 | 73 → 75 | 808 |
| 14.164 | -1.2 | 32.7 | -11.3 |  | same note |
| 14.422 | -0.5 | 23.2 | 0.3 | 74 → 59 | 808 |
| 14.417 | -0.5 | 26.6 | 0.7 |  | same note |
| 14.478 | -1.8 | 2.9 | 1.1 |  | same note |
| 14.495 | -1.8 | -0.3 | 1.1 |  | same note |
| 14.608 | -0.8 | 7.0 | 1.1 | 59 → 59 | slide or swell |
| 14.640 | -0.8 | 11.9 | 1.1 | 59 → 59 | slide or swell |
| 14.806 | -2.4 | 29.0 | -1.3 | 59 → 178 | 808 |
| 14.809 | -2.4 | 29.1 | -1.3 |  | same note |
| 14.867 | -4.0 | 1.0 | -1.3 |  | same note |
| 15.189 | -0.5 | 33.7 | 0.9 | 59 → 59 | 808 |
| 15.183 | -0.5 | 31.6 | 1.0 |  | same note |
| 15.189 | -0.2 | 33.1 | 1.0 |  | same note |
| 15.250 | -0.2 | 3.0 | 1.0 |  | same note |
| 15.575 | -1.2 | 21.7 | 0.9 | 59 → 59 | 808 |
| 15.569 | -0.8 | 25.3 | 0.9 |  | same note |
| 15.578 | -0.8 | 25.8 | 0.9 |  | same note |
| 15.636 | -0.8 | 2.6 | 0.9 |  | same note |
| 15.778 | -1.3 | -0.8 | 0.9 | 59 → 58 | slide or swell |
| 15.798 | -1.3 | 3.2 | 0.9 | 59 → 59 | slide or swell |
| 15.816 | -1.7 | 4.3 | 0.6 | 59 → 59 | slide or swell |
| 15.970 | -1.7 | 30.5 | 0.8 | 59 → 45 | 808 |
| 15.961 | -1.7 | 29.8 | 0.8 |  | same note |
| 16.016 | -1.5 | -0.3 | 0.8 |  | same note |
| 16.472 | -0.7 | 34.9 | 0.8 | 45 → 50 | 808 |
| 16.466 | -0.7 | 31.9 | 0.8 |  | same note |
| 16.544 | -1.1 | 1.0 | 0.8 | 51 → 50 | slide or swell |
| 16.800 | -2.0 | 7.3 | 0.5 | 48 → 49 | slide or swell |
| 16.985 | -0.9 | 14.8 | -0.4 | 50 → 50 | 808 |
| 16.977 | -0.9 | 28.0 | -0.4 |  | same note |
| 16.985 | -0.9 | 27.8 | -0.4 |  | same note |
| 17.041 | -0.9 | 2.5 | -0.4 | 60 → 50 | slide or swell |
| 17.061 | -0.9 | 0.5 | -0.4 | 61 → 50 | slide or swell |
| 17.499 | -0.3 | 30.4 | 0.4 | 49 → 75 | 808 |
| 17.499 | -0.3 | 29.1 | 0.4 |  | same note |
| 17.531 | -1.6 | 5.6 | 0.4 |  | same note |
| 17.551 | -1.6 | 5.1 | 0.4 |  | same note |
| 17.882 | -1.1 | 34.0 | -10.9 | 74 → 74 | 808 |
| 17.874 | -1.1 | 33.6 | -10.9 |  | same note |
| 17.891 | -3.0 | 25.0 | -10.9 |  | same note |
| 17.940 | -5.7 | 2.5 | -12.4 |  | same note |
| 18.129 | -22.5 | 2.7 | -6.0 | 75 → 74 | slide or swell |
| 18.268 | -0.6 | 27.5 | -3.9 | 74 → 178 | 808 |
| 18.251 | -0.6 | 37.5 | -3.9 |  | same note |
| 18.262 | -0.6 | 38.3 | -3.9 |  | same note |
| 18.341 | -3.4 | 0.1 | -3.9 | 59 → 59 | slide or swell |
| 18.657 | -2.3 | 28.5 | -1.6 | 59 → 178 | 808 |
| 18.646 | -2.3 | 35.9 | -1.6 |  | same note |
| 18.649 | -2.3 | 36.8 | -1.5 |  | same note |
| 18.709 | -3.9 | 2.2 | -1.4 |  | same note |
| 18.727 | -4.0 | -0.3 | -1.4 | 54 → 59 | slide or swell |
| 18.797 | -4.3 | -1.2 | -1.4 | 178 → 59 | slide or swell |
| 19.035 | -2.0 | 27.9 | -8.0 | 59 → 178 | 808 |
| 19.096 | -12.1 | 7.9 | -6.9 |  | same note |
| 19.188 | -10.2 | -0.3 | -5.1 | 178 → 59 | slide or swell |
| 19.220 | -9.9 | 0.3 | -5.0 | 59 → 59 | slide or swell |
| 19.421 | -1.2 | 16.4 | 1.3 | 59 → 59 | 808 |
| 19.406 | -1.2 | 32.0 | 1.3 |  | same note |
| 19.423 | -1.2 | 31.9 | 1.3 |  | same note |
| 19.482 | -1.1 | 2.5 | 1.3 | 63 → 59 | slide or swell |
| 19.624 | -0.6 | 3.8 | 1.3 | 59 → 58 | slide or swell |
| 19.810 | -0.9 | 29.5 | 0.1 | 59 → 178 | 808 |
| 19.865 | -2.7 | 2.8 | 0.1 |  | same note |
| 19.888 | -2.5 | -0.7 | 0.1 |  | same note |
| 20.193 | -1.5 | 20.8 | 1.2 | 59 → 44 | 808 |
| 20.169 | -1.5 | 31.0 | 1.3 |  | same note |
| 20.190 | -1.1 | 33.5 | 1.4 |  | same note |
| 20.227 | -1.1 | 8.0 | 1.4 |  | same note |
| 20.230 | -1.1 | 7.7 | 1.4 |  | same note |
| 20.265 | -1.1 | 0.8 | 1.4 | 55 → 44 | slide or swell |
| 20.288 | -0.8 | -1.2 | 1.4 | 50 → 44 | slide or swell |
| 20.579 | -0.2 | 29.5 | 1.6 | 44 → 50 | 808 |
| 20.582 | -1.7 | 29.2 | 1.6 |  | same note |
| 20.634 | -0.6 | 1.1 | 1.8 |  | same note |
| 20.762 | -0.6 | 4.9 | 2.2 | 50 → 47 | slide or swell |
| 20.796 | -0.3 | 8.6 | 2.2 | 49 → 66 | slide or swell |
| 20.857 | -0.3 | 8.5 | 2.2 | 67 → 55 | slide or swell |
| 20.907 | -0.3 | 5.7 | 2.2 | 62 → 49 | slide or swell |
| 21.095 | -0.4 | 23.9 | 2.3 | 49 → 50 | 808 |
| 21.090 | -0.4 | 26.3 | 2.6 |  | same note |
| 21.156 | -1.0 | -0.3 | 2.6 |  | same note |
| 21.313 | -0.3 | 6.7 | 2.6 | 46 → 50 | slide or swell |
| 24.683 | -0.3 | 44.1 | 2.0 | 34 → 50 | 808 |
| 24.671 | -0.3 | 42.7 | 2.0 |  | same note |
| 24.761 | -0.9 | -1.6 | 2.0 | 52 → 63 | slide or swell |
| 24.950 | -1.7 | 9.0 | 1.0 | 72 → 50 | slide or swell |
| 25.191 | -1.8 | 29.8 | -0.7 | 50 → 150 | 808 |
| 25.188 | -1.6 | 32.1 | -0.7 |  | same note |
| 25.194 | -1.6 | 30.4 | -0.7 |  | same note |
| 25.249 | -1.6 | 2.4 | -0.7 |  | same note |
| 25.272 | -1.6 | -0.2 | -0.7 | 47 → 50 | slide or swell |
| 25.507 | -3.4 | 4.1 | -2.4 | 50 → 49 | slide or swell |
| 25.702 | -1.3 | 30.9 | -0.6 | 50 → 74 | 808 |
| 25.699 | -1.3 | 31.5 | -0.6 |  | same note |
| 25.707 | -1.3 | 27.6 | -0.6 |  | same note |
| 25.751 | -2.5 | 3.4 | -0.6 |  | same note |
| 25.760 | -2.5 | 2.8 | -0.6 |  | same note |
| 26.088 | -3.6 | 33.0 | -12.4 | 74 → 75 | 808 |
| 26.082 | -3.6 | 32.1 | -12.4 |  | same note |
| 26.093 | -3.6 | 27.2 | -12.4 |  | same note |
| 26.122 | -4.7 | 3.6 | -14.8 |  | same note |
| 26.149 | -6.8 | 1.8 | -14.8 |  | same note |
| 26.305 | -14.6 | -0.0 | -10.5 | 149 → 73 | slide or swell |
| 26.334 | -14.6 | -0.6 | -8.8 | 149 → 74 | slide or swell |
| 26.477 | -2.7 | 30.3 | -6.8 | 74 → 178 | 808 |
| 26.468 | -2.7 | 35.8 | -6.8 |  | same note |
| 26.471 | -2.7 | 35.7 | -6.8 |  | same note |
| 26.538 | -4.3 | 0.4 | -6.8 |  | same note |
| 26.558 | -4.5 | -0.2 | -6.8 | 184 → 59 | slide or swell |
| 26.854 | -3.2 | 14.9 | -1.6 | 59 → 178 | 808 |
| 26.831 | -3.2 | 30.3 | -1.5 |  | same note |
| 26.845 | -3.2 | 30.8 | -1.5 |  | same note |
| 26.851 | -3.2 | 31.5 | -1.5 |  | same note |
| 26.926 | -4.0 | 0.8 | -1.4 | 61 → 59 | slide or swell |
| 26.950 | -3.9 | -0.8 | -1.4 | 178 → 59 | slide or swell |
| 27.243 | -2.8 | 24.1 | -4.7 | 59 → 178 | 808 |
| 27.225 | -2.8 | 29.4 | -4.5 |  | same note |
| 27.301 | -5.5 | 1.6 | -4.4 | 56 → 59 | slide or swell |
| 27.626 | -2.0 | 26.0 | 0.3 | 59 → 59 | 808 |
| 27.632 | -2.0 | 24.4 | 0.3 |  | same note |
| 27.684 | -2.3 | 2.9 | 0.3 |  | same note |
| 27.861 | -2.4 | 3.1 | 0.1 | 59 → 59 | slide or swell |
| 28.015 | -1.2 | 27.8 | -0.1 | 59 → 59 | 808 |
| 28.012 | -1.2 | 27.2 | -0.1 |  | same note |
| 28.070 | -2.8 | 1.5 | -0.1 |  | same note |
| 28.276 | -4.3 | 3.6 | -0.6 | 59 → 59 | slide or swell |
| 28.354 | -2.0 | 3.4 | -0.2 | 58 → 132 | slide or swell |
| 28.398 | -2.0 | 20.2 | -0.2 | 59 → 45 | 808 |
| 28.395 | -1.9 | 25.2 | 0.0 |  | same note |
| 28.398 | -1.9 | 26.3 | 0.0 |  | same note |
| 28.436 | -1.9 | 6.5 | 0.4 |  | same note |
| 28.471 | -1.9 | 0.2 | 0.4 | 48 → 44 | slide or swell |
| 28.590 | -2.0 | 3.8 | 0.4 | 44 → 44 | slide or swell |
| 28.784 | -0.5 | 30.4 | 0.8 | 44 → 50 | 808 |
| 28.781 | -0.5 | 28.0 | 0.8 |  | same note |
| 28.839 | -1.9 | 0.0 | 0.8 |  | same note |
| 29.025 | -2.2 | 6.1 | 0.8 | 50 → 50 | slide or swell |
| 29.254 | -12.8 | 5.7 | -9.3 | 49 → nan | slide or swell |
| 29.292 | -13.6 | 13.4 | -13.8 | 49 → nan | 808, too quiet |
