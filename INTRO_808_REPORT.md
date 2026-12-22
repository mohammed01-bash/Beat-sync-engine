# Intro 808 Report

Branch `intro-808`, from `last-hits`. Not pushed, not merged. I can't watch the videos, so nothing here says a song looks good.

| Step | Flag | Result |
|------|------|--------|
| 1 Double cuts, 12-17 s | part of `--cut-808` | The 6 useless cuts are gone; every cut from 17 s on is identical |
| 2 Missed beats before 12.3 s | `--intro-beats`, new, off by default, needs `--cut-808` | 10 cuts added, from 8.19 to 11.93 s |

Plain `--auto` gives exactly the same cut times as `last-hits` in all 18 songs. The three perfect presets are identical too.

## Cuts per song

| Song | plain `--auto` (= `last-hits`) | `--cut-808` before | `--cut-808` now | plus `--intro-beats` |
|------|---:|---:|---:|---:|
| **stillloveyou** | 6 | 39 | **33** | **43** |
| Deathwish20 | 23 | 47 | 47 | 47 |
| nyha20 | 21 | 67 | 67 | 67 |
| jessie | 34 | 39 | 39 | 39 |
| melisse20 | 33 | 41 | 41 | 41 |
| kaw | 70 | 140 | 140 | 140 |
| still_feel | 33 | 50 | 50 | 50 |
| 4raws20 | 19 | 37 | 37 | 37 |
| DEVILlie20 | 37 | 55 | 55 | 55 |
| wherewereyou20 | 31 | 36 | 36 | 36 |
| addiction20 | 29 | 37 | 37 | 37 |
| IVOXYGEN20 | 21 | 32 | 32 | 32 |
| Holla20sec | 12 | 18 | 18 | 18 |
| Don_t Like20 | 32 | 32 | 32 | 32 |
| ICEGERGERT30 | 53 | 53 | 53 | 53 |
| DarkFanYe20 | 39 | 39 | 39 | 39 |
| Dracula20 | 40 | 40 | 40 | 40 |
| Sleepwalker20 | 41 | 41 | 41 | 41 |

Equal counts in a row mean identical cut times.

## Step 1: what the drums-stem hits are

**They are the ringing 808, not new hits.** Demucs moved part of its low end into the drums stem. There the low band jumps 9-54 dB, which looks like a kick. In the full mix almost nothing starts at those moments, and the bass stem is already at full level. The vocals stem is below -50 dB, so it isn't vocal bleed.

Cut = hit minus the 2-frame lead. Level is the drums stem on the scale of the -5 dB limit. "Mix mean" is the average rise of the four bands in the full mix (falls count as 0).

| Cut removed | Hit | Label | Stem | Level (dB) | After the 808 (s) | Low rise, drums (dB) | Low rise, mix | Biggest mix rise | Mix mean |
|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| 12.434 | 12.501 | K+S | drums | -0.3 | 0.128 | 21.7 | 2.9 | 6.8 | 2.6 |
| 14.544 | 14.611 | K+S | drums | -0.1 | 0.189 | 47.4 | 2.4 | 3.7 | 2.3 |
| 15.290 | 15.357 | K+S | drums | -2.3 | 0.168 | 50.8 | 2.1 | 2.1 | 0.5 |
| 15.674 | 15.740 | K+S | drums | -3.9 | 0.165 | 52.6 | 2.3 | 2.3 | 0.9 |
| 16.628 | 16.695 | K+S | drums | -2.3 | 0.223 | 53.5 | 1.4 | 3.1 | 2.1 |
| 16.707 | 16.774 | K | drums | -1.4 | 0.302 | 9.2 | 0.6 | 1.9 | 0.6 |

For comparison, the real 808 strike at 12.374 raises the low end of the mix by about 30 dB.

**Rule.** With `--cut-808`, a drums-stem kick gets no cut when all three hold:
1. A struck 808 before it is loud enough for its own cut.
2. That low end is still ringing in the bass stem (within 15 dB of its loud level from 120 ms after the strike up to the hit).
3. Nothing starts in the full mix: the mean rise is under 3.0 dB and no band rises 9 dB.

Time since the 808 is not limited, and spacing is not used.

**The gap is real but narrow.** I measured every kick over a ringing 808 in the 18 songs (156 loud ones). The six above have a mean of at most 2.6 dB. The next loud ones are real kicks in jessie: 22.944 (3.3 dB) and 26.758 (3.5 dB). The rule also marks three hits that were already too quiet for a cut: stillloveyou 29.025, DEVILlie20 9.680 and 4raws20 7.422.

## Step 2: what carries the beat from 7 to 12.4 s

**The melody (the `other` stem) carries it.** The drums, bass and vocals stems have no loud hit there. From 8.25 to 10.1 s the beat is on melody hits with a small low thump. From 10.44 s each beat also has a deep kick-like thump, 20-46 dB up in the low band. Demucs left most of that in `other` too, and the quiet drums-stem hits you listed are the rest of it.

**The 808 pattern fits.** One unit is 0.128 s, and the 808s are 3 units (69% of the gaps) or 4 units (25%) apart. Extended backwards from the first 808 it lands on a real onset at every step to 8.25 s.

**It stops there.** Before 8.25 s the next steps would be 7.87 or 7.74. At 7.87 there is nothing. At 7.75 there is a soft sound whose low end rises only 9.9 dB. From 7 to 8.2 s the music swells without a steady beat, so nothing is cut there. You heard missed beats from about 7.9 s; the first real onset I can find is 8.25.

Every strong onset from 7.0 to 12.4 s, on any stem. Strong = mean rise in the mix of at least 4 dB and within 12 dB of the loudest moment; 16 weaker ones are left out. Stems below -30 dB are not shown. The unit counts back from the 808 at 12.374, and "Off" is the distance to it. Times differ by up to 20 ms between stems.

| Time | Peak level by stem (dB) | Mix low rise | Mix mean rise | 808 unit (0.128 s) | Off (ms) | |
|---:|---|---:|---:|---:|---:|---|
| 7.181 | mix -8.4, other -8.8 | 9.7 | 7.6 | -40 | -60 |  |
| 7.380 | mix -9.5, other -9.4 | 6.3 | 7.3 | -39 | +10 |  |
| 7.745 | mix -8.6, other -8.6 | 5.2 | 5.4 | -36 | -9 |  |
| 8.268 | mix -4.3, other -4.3 | 13.1 | 8.3 | -32 | +1 | **beat, cut** |
| 8.655 | mix -8.3, other -8.3 | 9.2 | 10.3 | -29 | +3 |  |
| 8.771 | mix -4.8, other -4.8 | 13.7 | 8.3 | -28 | -9 | **beat, cut** |
| 9.159 | mix -10.0, other -10.1 | 1.5 | 4.5 | -25 | -6 |  |
| 9.287 | mix -4.6, other -4.6 | 19.8 | 9.6 | -24 | -6 | **beat, cut** |
| 9.675 | mix -4.2, other -4.2 | 14.6 | 10.5 | -21 | -2 | **beat, cut** |
| 10.061 | mix -6.9, other -6.9 | 12.6 | 13.0 | -18 | -1 | **beat, cut** |
| 10.315 | mix -7.0, other -7.0 | 10.0 | 10.9 | -16 | -4 |  |
| 10.455 | mix -4.1, other -4.1, drums -21.9 | 46.4 | 13.9 | -15 | +8 | **beat, cut** |
| 10.588 | mix -11.2, other -12.8, drums -27.8 | 24.8 | 5.4 | -14 | +13 |  |
| 10.704 | mix -5.2, other -5.3 | -3.5 | 9.8 | -13 | +1 |  |
| 10.847 | mix -3.7, other -4.3, drums -15.1 | 24.2 | 9.3 | -12 | +15 | **beat, cut** |
| 11.089 | mix -3.6, other -3.6 | -3.1 | 8.3 | -10 | +0 |  |
| 11.230 | mix -1.4, other -1.3, drums -15.7 | 28.2 | 10.6 | -9 | +13 | **beat, cut** |
| 11.355 | mix -5.1, other -5.0, drums -25.9 | 12.7 | 9.7 | -8 | +10 |  |
| 11.613 | mix -2.5, other -4.2, drums -16.5 | 25.1 | 11.6 | -6 | +11 | **beat, cut** |
| 11.733 | mix -3.0, other -3.1, drums -26.5 | 15.5 | 11.0 | -5 | +4 |  |
| 11.992 | mix -0.7, other -1.3, drums -15.8 | 20.5 | 14.8 | -3 | +5 | **beat, cut** |
| 12.118 | mix -0.6, other -3.3, drums -10.8 | 12.8 | 15.6 | -2 | +3 |  |
| 12.376 | mix -0.2, other -5.9, drums -13.0, bass -2.3 | 29.5 | 20.7 | 0 | +5 |  |
| 12.382 | mix -0.2, other -5.9, drums -13.0, bass -2.3 | 30.2 | 20.6 | 0 | +11 |  |

The onsets that fit a unit but get no cut are melody notes between the beats: one or two units after a beat, not 3 or 4 before the next one.

**Rule (`--intro-beats`).** It only runs when the song's first cut is an 808. It starts at that 808 and goes back one of the song's own common 808 gaps at a time (gaps that make up at least 15% of all). A step gets a cut only when a real onset of the full mix is within 25 ms and:
- its low end rises at least 13 dB (the 10 beats: 13.8 or more; other onsets on a step: 9.9 or less), and
- its level is within `--min-level-db` (-5 dB) of the loudest moment within 1 s, not counting the drop itself.

The walk ends at the first step without such an onset. The pattern only chooses between real onsets and never places a cut by itself.

### Every cut added

All are on the full mix, from the `other` stem, and none was removed. `--debug` labels them `K808`.

| Cut | Onset | Low rise (dB) | Level in its section (dB) | Gap to the next beat (s) |
|---:|---:|---:|---:|---:|
| 8.188 | 8.255 | 15.8 | 0.0 | 0.534 |
| 8.722 | 8.789 | 13.8 | -0.6 | 0.513 |
| 9.236 | 9.302 | 20.1 | -0.3 | 0.387 |
| 9.622 | 9.689 | 16.2 | -0.1 | 0.383 |
| 10.005 | 10.072 | 15.7 | -3.3 | 0.386 |
| 10.391 | 10.458 | 51.6 | -2.7 | 0.386 |
| 10.777 | 10.844 | 28.5 | -2.2 | 0.383 |
| 11.160 | 11.227 | 29.2 | -0.8 | 0.386 |
| 11.546 | 11.613 | 26.2 | -2.3 | 0.386 |
| 11.932 | 11.999 | 21.8 | -0.6 | 0.375 |

### Other songs

The flag changes no other song.
- **nyha20:** no change. Its first 808 is at 0.34 s, so there is no intro before it and its quiet part stays without extra cuts from this flag.
- **jessie, melisse20:** drums come before the first loud 808, so the flag does nothing.
- **Deathwish20:** its first loud 808 is at 15.48 s and there are regular low hits before it, but none is one 808 gap before that 808 (15.10 is empty; the nearest is 14.99). The walk ends at once and nothing is added.

## Renders

In `output/review4/`, made with `--preview --seed 42`:
- `H/stillloveyou.mp4`: `--cut-808`, 33 cuts, all within 1 frame of their planned time.
- `I/stillloveyou.mp4`: the same plus `--intro-beats`, 43 cuts. All but four are on their planned frame. The cuts at 27.176, 27.559, 27.948 and 28.331 are one frame (33 ms) too early; see below.
- `debug_all.txt`: the debug output of both, and of the dry runs of nyha20, jessie, melisse20 and Deathwish20.

## Still unsolved

- **One frame lost in `I`:** the segment before 27.176 uses the last 11 frames of a clip but got only 10, because the start time is rounded to milliseconds and skips a frame. The next four cuts are one frame early; the last one, 28.717, is on time again. This is an older renderer bug that can hit any mode when a segment ends exactly at the end of a clip. I left it because this task may only change things behind the opt-in flags.
- **7.0-8.2 s:** no cuts, see above.
- **21.0-24.6 s:** still no cuts; the bass stem has no struck 808 there.
- **`H` has a long first shot:** without `--intro-beats` the first cut is at 12.307, so one clip loops with visible jumps at 5.9 and 11.9 s. In `I` this is gone.
- **Few examples:** the intro limits (13 dB, 15% of the gaps) come from one song. The ringing rule was checked on 18 songs, but only one has the problem, and the next real kick is just 0.7 dB away.

## Checks

- 678 tests pass (14 new). The baseline fixtures are untouched.
- Plain `--auto`: 18 of 18 songs identical to `last-hits`. `--cut-808`: 17 of 18 identical; stillloveyou loses only the six cuts above.
- `why20sec_perfect`, `thug_perfect` and `daynight_perfect`: identical.
