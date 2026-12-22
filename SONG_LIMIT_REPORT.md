# Song Limit Report

Branch `song-limit`, from `main`. Not pushed, not merged. I can't watch the videos, so nothing here says a song looks good.

| Step | Default | Result |
|---|---|---|
| 1 Level limit per song | on with `--auto` in spikes mode | 9 new songs gain 150 cuts, exactly the estimate for each song. The 18 older songs are identical |
| 2 Steady hits, `--steady-hits` | on with `--auto` in spikes mode | Check passed: only the 3 target songs change (+15, +6, +8) |
| 3 Double cuts, `--skip-doubles` | off in every mode | `pickup` changes 5 songs, `repeat` 9. All Falls Down loses 15 pickups, not 18: two of your rules conflict (see step 3) |
| 4 KIKA, redrum, STRUCT | no code change | Causes below |

"Before" is `main`, plain `--auto`. Times are cut times (2 frames before the hit), as in the `--debug` table.

## Cuts per song (all 46)

Bold = differs from the column it builds on. The last three columns are steps 1+2 plus `--skip-doubles`.

| Song | P90 (dB) | Limit (dB) | Before | Step 1 | Steps 1+2 | + pickup | + repeat | + both |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| 4raws20 | 0.2 | -5 | 19 | 19 | 19 | 19 | 19 | 19 |
| addiction20 | -0.2 | -5 | 29 | 29 | 29 | 29 | 29 | 29 |
| DarkFanYe20 | -0.2 | -5 | 39 | 39 | 39 | 39 | 39 | 39 |
| Deathwish20 | 0.1 | -5 | 23 | 23 | 23 | 23 | 23 | 23 |
| DEVILlie20 | 0.3 | -5 | 37 | 37 | 37 | 37 | 37 | 37 |
| Don_t Like20 | -1.3 | -5.34 | 32 | 32 | 32 | 32 | 32 | 32 |
| Dracula20 | -0.5 | -5 | 40 | 40 | 40 | 40 | 40 | 40 |
| Holla20sec | 0.3 | -5 | 12 | 12 | 12 | 12 | 12 | 12 |
| ICEGERGERT30 | 0.8 | -5 | 53 | 53 | 53 | 53 | 53 | 53 |
| IVOXYGEN20 | -0.2 | -5 | 21 | 21 | 21 | **20** | 21 | **20** |
| jessie | 0.2 | -5 | 34 | 34 | 34 | 34 | 34 | 34 |
| kaw | 0.2 | -5 | 70 | 70 | 70 | 70 | 70 | 70 |
| melisse20 | -0.1 | -5 | 33 | 33 | 33 | 33 | **32** | **32** |
| nyha20 | -0.2 | -5 | 21 | 21 | 21 | 21 | 21 | 21 |
| Sleepwalker20 | -0.2 | -5 | 41 | 41 | 41 | 41 | 41 | 41 |
| still_feel | -0.4 | -5 | 33 | 33 | 33 | 33 | 33 | 33 |
| stillloveyou | -0.6 | -5 | 6 | 6 | 6 | 6 | 6 | 6 |
| wherewereyou20 | -0.1 | -5 | 31 | 31 | 31 | 31 | 31 | 31 |
| **New songs** | | | | | | | | |
| All Falls Down | -0.6 | -5 | 85 | 85 | 85 | **70** | **83** | **68** |
| Angel Echo (Slowed) | -3.1 | -7.05 | 16 | **31** | 31 | 31 | 31 | 31 |
| Calvin Harris - I_m Not Alone | 0.0 | -5 | 56 | 56 | 56 | 56 | 56 | 56 |
| Calvin Harris - Thinking About You ft. Ayah Marar | -0.1 | -5 | 50 | 50 | **56** | 56 | 56 | 56 |
| crows | 0.2 | -5 | 32 | 32 | 32 | 32 | **31** | **31** |
| Happy Nation slowed | -1.4 | -5.38 | 31 | **38** | 38 | 38 | 38 | 38 |
| Hyper - Spoiler _ Cyberpunk 2077 OST | 0.4 | -5 | 28 | 28 | **36** | 36 | 36 | 36 |
| I Like That | 0.5 | -5 | 33 | 33 | 33 | 33 | 33 | 33 |
| i love u | -0.7 | -5 | 37 | 37 | 37 | 37 | 37 | 37 |
| I Was Made For Lovin | -0.4 | -5 | 45 | 45 | 45 | 45 | 45 | 45 |
| Kanye West - Can_t Tell Me Nothing | -4.9 | -8.92 | 7 | **37** | 37 | **36** | 37 | **36** |
| KIKA | 0.3 | -5 | 48 | 48 | 48 | **47** | **46** | **45** |
| Killaz From Da NorthRaw | -0.5 | -5 | 44 | 44 | 44 | 44 | **41** | **41** |
| Kodak Black - Transportin | 0.6 | -5 | 48 | 48 | 48 | **46** | **42** | **40** |
| Kungs vs Cookin_ on 3 Burners - This Girl | -2.2 | -6.2 | 58 | **62** | 62 | 62 | 62 | 62 |
| Kygo _ Selena Gomez - It Ain_t Me | 0.0 | -5 | 14 | 14 | **29** | 29 | 29 | 29 |
| Lacrim - A.W.A | -2.9 | -6.87 | 42 | **48** | 48 | 48 | 48 | 48 |
| LoVibe. - a good man with a broken heart | -2.0 | -5.96 | 57 | **59** | 59 | 59 | **53** | **53** |
| Miki Matsubara - Stay With Me HD | -1.8 | -5.79 | 55 | **56** | 56 | 56 | **55** | **55** |
| Navjaxx - Signals | -0.6 | -5 | 35 | 35 | 35 | 35 | 35 | 35 |
| redrum | 0.2 | -5 | 31 | 31 | 31 | 31 | 31 | 31 |
| Signals (super slowed) | -0.8 | -5 | 35 | 35 | 35 | 35 | 35 | 35 |
| Softcore30 | -1.0 | -5 | 44 | 44 | 44 | 44 | 44 | 44 |
| Tame Impala - Let It Happen | -5.4 | -9.42 | 4 | **76** | 76 | 76 | 76 | 76 |
| The Black Eyed Peas - Let_s Get It Started | 0.3 | -5 | 53 | 53 | 53 | 53 | **46** | **46** |
| the kill 2 | 0.3 | -5 | 26 | 26 | 26 | 26 | 26 | 26 |
| UdieNnx - STRUCT | -19.0 | -12 | 2 | 2 | 2 | 2 | 2 | 2 |
| VYZEE - SOPHIE | -4.3 | -8.29 | 16 | **29** | 29 | 29 | 29 | 29 |

## Step 1: level limit per song

`limit = min(-5, P90 - 4)`, never below -12 dB. P90 is the 90th percentile of the levels of the onset peaks that carry a kick or snare label, measured exactly where the gate itself measures.

- **Why some songs need it:** the drums stem is scaled to the song's peak, so one much louder spike pushes every normal hit down. In Tame Impala the loud kicks and snares sit at -5.4 dB, in most songs at 0 dB.
- **Older songs:** no cut changes. Don_t Like20 is the only one whose limit moves (-5.34), and nothing lies between -5.34 and -5.
- **4raws20:** its limit stays -5 (P90 is +0.2 dB). The quiet false kicks at 2.54 and 2.74 (-11 and -10 dB) still get no cut.
- **STRUCT:** P90 is -19 dB, so the -12 floor applies and nothing is added.
- `--min-level-db` still wins. If the drums stem is not both the analyzed and the gated signal (for example `--analyze-on mix`), the limit stays -5.

Cuts added (time, label, level in dB):

- **Angel Echo (Slowed)** (+15): 3.556 K -5.9, 5.161 K -5.4, 6.754 K -6.0, 8.348 K -5.7, 9.953 K -6.1, 11.549 K -5.6, 13.151 K -5.5, 14.748 K -5.9, 15.949 K -6.0, 16.344 K -5.4, 17.952 K -6.0, 19.543 K -5.4, 21.139 K -5.8, 22.741 K -5.8, 24.343 K -6.0
- **Happy Nation slowed** (+7): 5.770 K+H -5.2, 7.848 K+H -5.2, 9.233 K+S -5.0, 14.791 K+H -5.1, 22.419 K+S -5.2, 24.332 S -5.1, 25.893 K+H -5.2
- **Kanye West - Can_t Tell Me Nothing** (+30): 6.801 K+H -5.2, 9.033 S -8.7, 9.230 K -5.9, 9.607 K -5.5, 11.665 K+H -5.7, 12.034 S -8.8, 12.231 K -5.5, 12.606 K -5.7, 14.663 K+H -6.1, 15.032 S -8.7, 15.232 K -5.6, 15.607 K -6.4, 15.798 K+H -5.0, 17.670 K+H -5.4, 18.033 S -8.4, 18.225 K -5.7, 18.608 K -5.9, 20.666 K+H -6.5, 21.232 K -5.8, 21.606 K -6.7, 22.529 S -8.3, 24.230 K -6.0, 24.607 K -6.1, 26.668 K+H -5.8, 27.231 K -5.9, 27.606 K -6.9, 27.797 K+H -5.5, 28.532 S -8.8, 29.669 K+H -6.0, 30.227 K -5.7
- **Kungs vs Cookin_ on 3 Burners - This Girl** (+4): 7.558 S -5.7, 10.263 S -5.6, 12.228 K+S -6.2, 14.318 K+S -5.1
- **Lacrim - A.W.A** (+6): 4.363 K -6.4, 7.796 S -5.7, 12.600 S -5.1, 14.997 S -5.0, 17.401 S -5.6, 22.201 S -5.6
- **LoVibe. - a good man with a broken heart** (+2): 19.339 S -5.5, 21.952 S -5.1
- **Miki Matsubara - Stay With Me HD** (+1): 6.162 K+S -5.1
- **Tame Impala - Let It Happen** (+72): 0.029 K+S -5.6, 0.517 K+S -5.5, 0.990 K+S -5.8, 1.466 K+S -6.3, 1.713 K+S -6.0, 1.948 K+S -6.0, 2.432 K+S -6.0, 2.911 K+S -6.3, 3.634 K+S -5.8, 3.872 K+S -5.2, 4.365 K+S -7.1, 4.827 S -7.1, 5.323 K+S -6.5, 5.561 K+S -5.8, 5.799 K+S -5.4, 6.278 K+S -5.7, 6.748 K+S -5.1, 7.230 K+S -6.1, 7.477 K+S -6.3, 7.709 K+S -5.4, 8.197 K+S -6.5, 9.146 K+S -6.1, 9.387 K+S -6.2, 9.625 K+S -5.9, 10.124 K+S -6.0, 10.585 K+S -6.1, 11.082 K+S -5.9, 11.317 K+S -6.3, 11.552 K+S -5.8, 11.784 S -8.9, 12.034 K+S -5.7, 12.986 K+S -5.6, 13.238 K+S -5.8, 13.462 K+S -6.2, 13.717 S -8.4, 13.952 K+S -6.3, 14.417 S -6.1, 14.916 K+S -6.2, 15.145 K+S -6.6, 15.389 K+S -5.9, 15.633 K+S -6.5, 15.845 K+S -8.7, 15.888 K+S -6.0, 16.350 K+S -5.2, 16.852 K+H -5.5, 17.073 K+S -6.5, 17.795 K+S -5.9, 18.271 K+S -6.0, 18.747 K+S -5.8, 18.994 K+S -6.1, 19.229 K+S -6.2, 19.714 K+S -5.9, 20.190 K+S -6.1, 20.675 K+S -6.1, 20.915 K+S -5.5, 21.153 K+S -6.0, 21.635 K+S -6.4, 22.111 K+S -5.6, 22.605 K+S -6.3, 22.837 K+S -5.8, 23.075 K+S -6.0, 23.563 K+S -6.3, 24.033 K+S -6.1, 24.515 K+S -5.5, 24.755 K+S -5.7, 24.991 K+S -5.9, 25.475 K+S -5.4, 25.954 K+S -5.4, 26.427 K+S -6.0, 26.677 K+S -6.0, 26.915 K+S -6.0, 27.408 K+S -7.1
- **VYZEE - SOPHIE** (+13): 5.088 S -8.2, 6.740 K+S -5.3, 7.303 K+S -5.1, 7.840 K+S -5.9, 8.394 K+H -5.2, 11.149 K+S -5.6, 11.697 K+S -5.2, 12.803 K+S -5.2, 13.363 K+S -5.8, 15.009 K+H -7.4, 16.112 K+S -5.3, 17.221 K+H -5.3, 17.772 K+S -5.2

## Step 2: steady hits

Where no cut falls for 2.5 s or more, a series of at least 5 hits without a kick/snare label gets cuts. All limits come from the 46 songs:

| Rule | Value | Measured |
|---|---|---|
| Evenly spaced | each gap within 5% of the series' own | the 3 songs: within 2% |
| Apart | at least 0.5 s | given |
| Stands out: louder than every other onset within 0.5 s | 6 dB | the 3 songs: 8.3 dB or more. Elsewhere: Holla20 2.4, I Like That 1.1, Deathwish20 0.8. A single 4raws20 hat has 7.7 and a single KIKA hat stands alone, but neither is part of a series |
| Loud | at most 5 dB under the level limit (-10 for a standard song) | the 3 songs: -8.1 dB or louder. The next steady pattern, Kygo's own quiet offbeat hats: -16.9 |
| One weaker hit between two loud ones | real onset within 15 dB of the series' median | Hyper Spoiler 7.29 is 12.7 dB below; its next hit (10.04 s) is 27.7 below |

An empty step ends the series, so no cut is placed without an onset. I Like That (fast hats), KIKA 12.5-15.5 s, Softcore 20.7-23.1 s and crows 6.8-10.1 s are unchanged.

- **Calvin Harris - Thinking About You ft. Ayah Marar** (+6): 0.285 H -4.2, 1.225 H -3.6, 2.160 H -3.4, 3.103 H -4.7, 4.037 H -4.4, 4.975 H -5.0
- **Hyper - Spoiler _ Cyberpunk 2077 OST** (+8): 4.615 no label -5.0, 5.274 no label -4.7, 5.947 no label -2.5, 6.624 no label -5.4, 7.291 no label -17.7, 7.956 no label -7.5, 8.615 no label -2.7, 9.276 no label -8.1
- **Kygo _ Selena Gomez - It Ain_t Me** (+15): 2.470 H -5.4, 3.666 H -5.4, 4.865 H -5.3, 6.066 H -5.1, 7.265 H -5.2, 8.470 H -6.1, 9.668 H -5.2, 10.867 H -5.8, 12.066 H -4.2, 13.267 H -6.1, 14.466 H -4.3, 15.665 H -5.7, 16.869 H -4.2, 18.071 H -6.3, 19.276 H -6.7

The 5 thresholds separate the 46 songs clearly, but the positive examples are only 3 songs.

## Step 3: `--skip-doubles`

**All Falls Down, 15 instead of 18.** There are 18 kicks up to 0.2 s before a snare. In 3 of them (3.675, 14.211, 24.750) another kick follows 0.18-0.19 s after the snare. That breaks "no other cut within 0.2 s of either", and it makes 3 cuts less than 0.2 s apart, which you defined as a roll that must never be touched. 3.67/3.82 is also one of your examples. I followed the rules, so these 3 stay. To drop them too, the roll limit would have to go below 0.18 s; This Girl's roll runs at 0.12-0.14 s.

**`repeat` in a row:** a kick is compared with the last kick that stays. In melisse20 (7.28, 7.57, 7.87) only 7.57 goes.

**Not touched:** This Girl's roll (12.5-14.1 s) and Stay With Me 6.85/6.98 and 8.09/8.23. `repeat` does remove one other cut in Stay With Me, 24.001.

Cuts `pickup` removes:

- **IVOXYGEN20** (-1): 19.432 K+H -0.2
- **All Falls Down** (-15): 1.042 K -1.4, 2.345 K+H -2.3, 6.307 K -2.4, 7.625 K -2.7, 8.943 K -2.2, 11.572 K -3.2, 12.896 K+H -2.9, 16.849 K -3.0, 18.161 K+H -2.5, 19.482 K+H -1.2, 22.117 K -2.6, 23.429 K+H -1.9, 27.374 K -2.4, 28.700 K+H -2.6, 30.015 K -2.2
- **Kanye West - Can_t Tell Me Nothing** (-1): 18.608 K -5.9
- **KIKA** (-1): 27.606 K -3.1
- **Kodak Black - Transportin** (-2): 9.143 K+H 0.3, 19.360 K+H -0.9

Cuts `repeat` removes:

- **melisse20** (-1): 7.567 K -0.9
- **All Falls Down** (-2): 3.161 K+H -2.0, 30.827 K -3.1
- **crows** (-1): 14.521 K -0.8
- **KIKA** (-2): 20.675 K+H 0.7, 23.208 K -0.3
- **Killaz From Da NorthRaw** (-3): 4.185 K+H -1.0, 11.561 K+H -0.8, 18.945 K+H -1.2
- **Kodak Black - Transportin** (-6): 5.643 K+H 0.1, 8.191 K+H 0.3, 10.748 K+H -0.1, 15.851 K+H -0.4, 18.405 K+H -0.1, 20.959 K+H -0.8
- **LoVibe. - a good man with a broken heart** (-6): 8.409 K -4.3, 11.015 K -3.3, 13.624 K -4.3, 16.234 K -2.2, 18.840 K -4.0, 21.450 K -1.6
- **Miki Matsubara - Stay With Me HD** (-1): 24.001 K+H -3.5
- **The Black Eyed Peas - Let_s Get It Started** (-7): 8.040 K+H -1.5, 11.465 K -2.7, 13.752 K+H -1.4, 16.039 K+H -1.4, 20.608 K+H -0.9, 22.889 K+H 0.1, 25.188 K+H -1.2

With `pickup,repeat` each song loses the sum of both.

## Step 4: what I found (no code change)

### KIKA
- **7.12 and 10.61-10.93 are hats**, not snares or toms. Their mid band is about 25-47 dB below the song's snares, and their sound is 3-5 dB from the other hats but 11-14 dB from the snares.
- **Around 7 s:** the beat is in the bass stem. A struck 808 at 7.05 s is as loud as the song gets (-0.3 dB). `--cut-808` gives it a cut, but it adds 21 cuts in the whole song, the bass line included.
- **Around 9 and 10 s:** there are no drums. The drums stem has one quiet hat at 9.17 (-9 dB). What you hear are vocal onsets (9.15, 9.64, 9.97, 10.32) and a melody (9.31, 9.95, 10.27). No drum rule can catch these.
- **Extra cut at 12.10:** a wrong label. The hit is labelled snare, but its sound is 13.1 dB from the song's snares and 5.5 dB from its hats, and its mid band is only just inside the limit. The real kick comes 0.14 s later (12.246). `drop_false_snares` misses it because it wants 3 dB or less to the hats.

### redrum
- **Two real beats are missed: 10.57 and 16.15.** The snare+kick falls on the same place in the bar at 7.78, 13.36, 18.94 and 21.73. At these two places the kick went into the bass stem (struck 808s at -2.2 and -0.1 dB). What is left in the drums stem is a snare just under the limit (-5.5 dB) and a hat. `--cut-808` adds exactly these 2 cuts and nothing else.
- **Loud hats:** 23 hats are about 7 dB louder than the 47 soft ones and are a different sound (10 dB apart, 2 dB within each group). They fall between the kicks, for example 6.47, 7.34, 8.38, 9.25, 9.78, 10.12, 12.05 and 12.92. If you miss more than the two beats above, it is these.

### STRUCT
- **The kick is in the bass stem.** That stem holds all of the song's low end, with a hit every 0.465 s (for example 6.03, 6.50, 6.95, 7.41, 7.87), which is the 129 BPM beat. The drums stem's low end is 55 dB below the mix.
- **Snares and hats** are split between `vocals` (most of the energy above 2 kHz) and `other`.
- `--cut-808` doesn't solve it (5 cuts): the bass never stops between the kicks, so the kick attacks don't rise enough to count as struck.

## Checks

- Tests: 718 passed, 40 of them new. The baseline fixtures are untouched.
- The 3 `*_perfect` presets give the same cut lists as `main`.
- `--cut-808 --intro-beats` gives the same cuts as `main` on stillloveyou, nyha20, jessie, Deathwish20 and melisse20.
- The 15 videos have the same cut lists as the dry runs. The frame check found every cut within 1 frame, except in `L/black_eyed_peas_repeat`: the tool missed one of 3 fast cuts there. The frames themselves show all three in the right place (frames 122, 126, 130).

## Still unsolved

- **Tame Impala 15.845 and 15.888:** two cuts 43 ms apart, one frame of video, new with step 1. They look like one snare detected twice. KIKA 20.67 and 27.61 have similar pairs (78 and 55 ms), which were there before.
- **Hyper Spoiler 9.3-21.2 s** has no cuts. The hits there are 9-40 dB quieter, except a single loud one at 11.38. One clip loops, with visible jumps at 15.2 and 21.1 s.
- **Songs that sit just at the limit:** in Can't Tell Me Nothing the added snares are at -8.3 to -8.8 dB, with the limit at -8.9. A slightly quieter song would lose them.
- **KIKA, redrum and STRUCT:** see step 4.
