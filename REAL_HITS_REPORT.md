# Real Hits Report

Branch `real-hits`, from `overnight-fixes`. Not pushed, not merged. I can't watch the videos, so nothing here says a song looks good.

| Step | Commit | Result |
|------|--------|--------|
| 1 New `--auto` default | `f3f6de8` | Passed: all 11 songs give exactly the cut times of the reference command on `a0d8e30` |
| 2 Good songs | (no code) | At most 2 cuts differ per song; 3 of 7 songs are identical |
| 3 `--match-snares`, opt-in | `3caa395` | Hypothesis: true for still_feel, half true for melisse20, wrong for Deathwish20. Adds 4 cuts in total |

## Cuts per song

`a0d8e30 cmd` is the reference command from the task. `a0d8e30` and `main` are plain `--auto` on those commits. A = new plain `--auto`. B = A + `--match-snares`.

| Song | a0d8e30 cmd | a0d8e30 | main | A | B |
|------|---:|---:|---:|---:|---:|
| Don_t Like20 | 32 | 25 | 26 | 32 | 32 |
| stillloveyou | 6 | 6 | 34 | 6 | 6 |
| Deathwish20 | 23 | 6 | 46 | 23 | 23 |
| 4raws20 | 20 | 47 | 18 | 20 | 20 |
| still_feel | 35 | 33 | 34 | 35 | **38** |
| nyha20 | 21 | 20 | 45 | 21 | 21 |
| jessie | 34 | 35 | 36 | 34 | 34 |
| kaw | 70 | 65 | 92 | 70 | 70 |
| melisse20 | 40 | 39 | 42 | 40 | **41** |
| ICEGERGERT30 | 53 | 46 | 46 | 53 | 53 |
| DarkFanYe20 | 39 | 47 | 47 | 39 | 39 |
| Dracula20 | - | 40 | 46 | 40 | 40 |
| DEVILlie20 | - | 38 | 55 | 37 | 37 |
| wherewereyou20 | - | 32 | 41 | 31 | 31 |
| addiction20 | - | 29 | 29 | 29 | 29 |
| IVOXYGEN20 | - | 20 | 32 | 21 | 21 |
| Sleepwalker20 | - | 39 | 39 | 41 | 41 |
| Holla20sec | - | 12 | 18 | 12 | 12 |

## Every cut B adds or removes

Nothing is removed. ICEGERGERT30, nyha20, kaw and DarkFanYe20 keep the step 1 list exactly.

| Song | Cut | Label in A | Label in B | Level (dB) |
|------|---:|---|---|---:|
| still_feel | 0.502 | none | `S*` | -6.87 |
| still_feel | 1.643 | none | `S*` | -6.22 |
| still_feel | 2.789 | H | `S*` | -5.97 |
| melisse20 | 17.250 | H | `S*` | -0.08 |

**still_feel after 8 s: no cut added.**

## Step 1

- Plain `--auto` = `--mode spikes --analyze-on drums --hits kick,snare --min-interval 0 --min-level-db -5 --snap-to-onset 40 --lead-frames 2`. No density filter, no 808 detection.
- `--auto --mode beats` keeps the beat grid. My choice: without `--mode`, an option that only works on the grid (`--style`, `--subdivide` 2+, `--beat-step` 2+, `--density auto`, `--cut-on downbeats`) also selects it, instead of being ignored.
- 808 detection needs `--detect-808` in every mode, so `--auto --mode beats` also has no 808 cuts now. That differs from `main`.
- The table shows the level limit really used: `-5.0` in spikes mode, `-4` in drops mode where it said "unset".
- `--save-preset` with `--auto` used to write parser defaults such as `mode: beats`, which would have overridden `--auto` on reload. It now writes only chosen options and the mode.
- The 3 `*_perfect` presets: cut lists identical to `main`, checked by running both.
- Baseline fixtures untouched. The tests pass `--mode beats`, so the table's `mode` row reads `set by you (auto: ...)`; the test expects that one line to change and compares every other byte with the fixture.

## Step 2: good songs, a0d8e30 vs new `--auto`

| Song | Removed | Added |
|------|---------|-------|
| Sleepwalker20 | - | 3.576 (S, -3.4 dB), 20.683 (K+S, -1.0 dB) |
| DEVILlie20 | 8.055 (K, -9.5 dB, under the limit) | - |
| wherewereyou20 | 19.540 (K+H, -9.0 dB, under the limit) | - |
| IVOXYGEN20 | - | 21.058 (K+H, -0.9 dB) |
| Dracula20, addiction20, Holla20sec | - | - (identical) |

Sleepwalker20 changes most. Both of its added cuts are hits the old version dropped as "too close". No other cut moved.

## Step 3: same sound, different label?

**Method.** Spectrum shape of each hit from 200 Hz to 16 kHz over its first 70 ms, with the level removed. The distance to a group is the median RMS dB difference to its 3 nearest hits. For scale: two confirmed snares of one song are typically 1-3 dB apart; snares and hats are typically 7-18 dB apart.

| Hit | to snares/claps | to hats | Verdict |
|-----|---:|---:|---|
| still_feel 0.569 / 1.710 / 2.856 | 2.9 / 2.6 / 2.2 | 6.9 / 6.5 / 6.3 | the clap, fading in |
| Deathwish20, the 8 listed hits | 6.1-12.6 (`S`), 11.0-16.8 (`K+S`) | 2.9-4.4 | hats, not claps |
| melisse20, the 8 listed `H` hits | 1.5-4.3 (`S`), 5.1-7.9 (`K+S`) | 1.7-2.5 | same sound as its `S` hits, see below |

Hit times are 20-30 ms before the table times.

- **still_feel: true.** Three claps missed a fixed threshold by 0.4-2.2 dB because they are quieter.
- **Deathwish20: wrong.** Nothing changed.
- **melisse20: one sound with two labels, but probably not a snare.** Its `S`-only and `H` hits form one group, and the fixed mid-band threshold (-12 dB) cuts through it (-9 to -18 dB). The confirmed `S` hits are as close to the `H` hits as to each other. Nearly all of the group falls halfway between two kicks (0.48-0.50 of the gap), is as bright as the song's brightest hits, and differs from the backbeat snare (`K+S`) by 5-8 dB. That pattern fits an offbeat open hat, so the odd ones out may be the `S` labels that already get cuts. "Matches the snares better than the hats" does not hold, so I forced no fix.
- **melisse20 17.316** is different: 2.4 dB from the snares, 5.4 from the hats, right after two `S` hits of the same fill.

**The rule.** A hat or untyped hit becomes `S*` when it is within 3.4 dB of the song's snares and at least 2 dB closer to them than to its hats and kicks.
- 3.4 dB: median over the songs of the 90th percentile of a confirmed snare's distance to the other snares.
- 2 dB: twice the largest margin in melisse20's ambiguous group (1.0). The four hits that got cuts have margins of 3.0-4.2.
- In 21 songs it relabels 5 hits: the 4 above and Sleepwalker20 3.248, which stays under the limit and gets no cut.

**Level exception.** An `S*` hit may be up to 3 dB quieter than the snares it matched, and never more than 3 dB under the -5 dB limit. In 19 of 20 songs, 90% of the confirmed snares are within about 3.3 dB of the song's median. The support is thin: only the 3 still_feel claps use it, and Sleepwalker20 3.248 misses it by about 0.2 dB. Keep the flag opt-in.

## Still unsolved

1. **still_feel after 8 s, likely cause of "too many cuts":** 8 of A's 29 cuts there are offbeat hats labelled `K+H` (cuts near 8.24, 9.95, 11.66, 12.23, 13.38, 13.94, 17.95, 19.66). They are 1.8-2.8 dB from the hats and over 10 dB from the kicks. Their low band rises 3.2-4.7 dB, just over the 3 dB threshold; real kicks there rise 44-59 dB. Requiring a larger rise would probably remove them. I didn't, because step 1 had to match the reference exactly. Across the 18 songs, kick cuts with a rise under 6 dB are otherwise rare: 4raws20 1, nyha20 1, melisse20 2, still_feel 1 more.
2. **melisse20:** the offbeat sound still gets cuts on some hits and not on others. Either all or none would be consistent; that is your call.
3. **Visible jumps without a hit:** Deathwish20 has no cut before 16.9 s and stillloveyou none before 12.4 s. One 5.9 s clip loops there, and the loop point shows as a jump at 5.93 and 11.87 s (stillloveyou also at 23.93 s). This is the renderer's existing behaviour for segments longer than the clips.
4. **stillloveyou has only 6 cuts:** its kicks are 808s in the bass stem, which `--auto` now ignores as requested.
5. A song with several mislabelled copies of its snare can hide them from `--match-snares`, because they count as its hats. Songs with fewer than 3 confirmed snares or 3 hats are never relabelled.

## Checks

- Tests: 631 passed (606 before).
- 27 previews in `output/review/` (`A`, `B`, `good_old`, `good_new`), all with `--preview --seed 42`; all debug output in `output/review/debug_all.txt`. No older render was deleted.
- Every render has the same cut list as its dry run. `tools/check_cut_timing.py` finds every cut within 1 frame in 25 of the 27 videos. In A/Don_t_Like20 and good_new/Sleepwalker20 the tool failed to detect one cut each in a run of fast cuts and paired some following cuts wrongly; I checked the frame differences around those cuts directly, and they are on the planned frames.
