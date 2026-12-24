# Main Beats Report

Branch `main-beats`, from `main`. Not pushed, not merged. I can't watch or hear the videos, so nothing here says a song looks good.

`--main-beats` (off by default, used with `--auto`) keeps only the cuts on the song's tracked beats. All 45 points of the check list pass, without any special case. Without the flag the output of all 46 songs is identical to `main`.

## Cuts per song (all 46)

Step 1 = only hits on a beat, plus rolls. Step 2 = step 1 plus quiet snares, which is what `--main-beats` does. Bold = differs from the column before. Offset = median of hit minus tracked beat, so negative means the grid is late. Spread = median distance of the hits from that offset.

| Song | `--auto` | Step 1 | Step 2 | Offset (ms) | Spread (ms) | Grid fits |
|---|--:|--:|--:|--:|--:|---|
| 4raws20 | 19 | **15** | 15 | -29 | 7 | yes |
| addiction20 | 29 | 29 | 29 | -13 | 5 | yes |
| DarkFanYe20 | 39 | **23** | 23 | -27 | 10 | yes |
| Deathwish20 | 23 | **22** | 22 | -7 | 5 | yes |
| DEVILlie20 | 37 | **26** | 26 | -20 | 5 | yes |
| Don_t Like20 | 32 | **29** | 29 | -11 | 6 | yes |
| Dracula20 | 40 | 40 | 40 | -10 | 4 | yes |
| Holla20sec | 12 | **5** | 5 | -24 | 5 | yes |
| ICEGERGERT30 | 53 | **26** | 26 | -18 | 7 | yes |
| IVOXYGEN20 | 21 | **14** | 14 | -19 | 6 | yes |
| jessie | 34 | **31** | 31 | -13 | 5 | yes |
| kaw | 70 | 70 | 70 | -15 | 5 | yes |
| melisse20 | 33 | **32** | 32 | -6 | 6 | yes |
| nyha20 | 21 | **19** | 19 | -11 | 13 | yes |
| Sleepwalker20 | 41 | **38** | **39** | -11 | 3 | yes |
| still_feel | 33 | 33 | 33 | -11 | 6 | yes |
| stillloveyou | 6 | 6 | 6 | -19 | 6 | **no** |
| wherewereyou20 | 31 | 31 | 31 | -23 | 4 | yes |
| **New songs** | | | | | | |
| All Falls Down | 85 | **49** | 49 | -23 | 7 | yes |
| Angel Echo (Slowed) | 31 | **30** | 30 | -17 | 6 | yes |
| Calvin Harris - I_m Not Alone | 56 | **53** | 53 | -12 | 7 | yes |
| Calvin Harris - Thinking About You ft. Ayah Marar | 56 | **51** | 51 | -7 | 6 | yes |
| Happy Nation slowed | 38 | **31** | 31 | -20 | 4 | yes |
| Hyper - Spoiler _ Cyberpunk 2077 OST | 36 | **35** | 35 | -24 | 12 | yes |
| I Like That | 33 | **32** | 32 | -18 | 8 | yes |
| I Was Made For Lovin | 45 | **44** | 44 | -10 | 4 | yes |
| KIKA | 48 | **32** | 32 | -22 | 5 | yes |
| Kanye West - Can_t Tell Me Nothing | 37 | **14** | **24** | -13 | 10 | yes |
| Killaz From Da NorthRaw | 44 | **14** | 14 | -14 | 5 | yes |
| Kodak Black - Transportin | 48 | **23** | 23 | -19 | 5 | yes |
| Kungs vs Cookin_ on 3 Burners - This Girl | 62 | **53** | 53 | -15 | 7 | yes |
| Kygo _ Selena Gomez - It Ain_t Me | 29 | 29 | 29 | -19 | 3 | yes |
| Lacrim - A.W.A | 48 | **28** | 28 | -13 | 2 | yes |
| LoVibe. - a good man with a broken heart | 59 | 59 | 59 | -18 | 11 | **no** |
| Miki Matsubara - Stay With Me HD | 56 | **49** | 49 | -9 | 7 | yes |
| Navjaxx - Signals | 35 | 35 | 35 | -9 | 3 | yes |
| Signals (super slowed) | 35 | 35 | **52** | -8 | 5 | yes |
| Softcore30 | 44 | 44 | 44 | -18 | 5 | yes |
| Tame Impala - Let It Happen | 76 | **58** | 58 | -20 | 5 | yes |
| The Black Eyed Peas - Let_s Get It Started | 53 | **44** | 44 | -16 | 9 | yes |
| UdieNnx - STRUCT | 2 | 2 | 2 | - | - | **no** |
| VYZEE - SOPHIE | 29 | 29 | **35** | -7 | 6 | yes |
| crows | 32 | **31** | 31 | -11 | 7 | yes |
| i love u | 37 | 37 | 37 | -7 | 5 | yes |
| redrum | 31 | **12** | **13** | -10 | 3 | yes |
| the kill 2 | 26 | **25** | 25 | -10 | 7 | yes |

## Check list

Times are cut times, 2 frames before the hit, as in `output/review5/debug_all.txt`. The snares to gain are hit times: they were dropped there, so they had no lead yet.

| Check | Result |
|---|---|
| Happy Nation 0.72, 2.11, 7.67, 13.22, 16.00, 18.78, 24.33 go | pass (7/7, each about 190 ms before a beat) |
| This Girl 8.78, 10.26 go | pass |
| Hyper Spoiler 25.45 goes | pass |
| Tame Impala: the hits halfway between beats go | pass (17/17) |
| Tame Impala: one of 15.85/15.89 goes | pass (15.89 stays, it is 2.7 dB louder) |
| This Girl roll 12.47-14.08 stays | pass (14/14) |
| Sophie: all cuts from 6.74 s stay | pass (28/28) |
| Kygo: all cuts stay | pass (29/29) |
| Angel Echo: all stay except 15.95 | pass (30/30, 15.95 goes) |
| Can't Tell Me Nothing gains 7.62, 10.62, 13.62, 16.62, 19.62, 25.62 | pass (6/6) |
| Sophie gains 0.76, 1.31, 2.42, 2.96, 3.52, 5.72 | pass (6/6) |
| 4raws20 gains no false cuts | pass (nothing added: it has no snare-only hits) |

## Step 1: how it chooses

- **Beats:** every beat Beat This! tracked, also when the `--auto` table says half-time.
- **Offset:** for each beat, the nearest loud kick or snare within 100 ms; the median distance is the offset. The grid is late in every song, by 6 to 29 ms.
- **On the beat:** within 70 ms, your value. It didn't need tuning.
- **Two hits on one beat:** the louder one stays (debug `Level(dB)`). The other also reads `no (off beat)`.
- **Rolls:** Don_t Like20 1.87-3.70 (13 hits); melisse20 16.94-17.40 (4 hits); still_feel 7.38-7.94 (5 hits); KIKA 19.72-20.36 (5 hits); Kungs vs Cookin_ on 3 Burners - This Girl 12.47-14.08 (14 hits); Miki Matsubara - Stay With Me HD 25.12-25.66 (5 hits). These cuts read `yes (roll)`.

**When does the grid not fit?** All `--auto` cuts stay, and the reason is printed, when one of these fails:

| Test | Limit | Songs that fit | Songs that don't |
|---|---|---|---|
| Regular beat gaps (1, 2, 3 ... beats, +/-20%) | 70% | 91% or more | LoVibe 34% |
| Beats with a loud kick/snare on them | 4 | 5 or more | stillloveyou 3 |
| Spread of the hits around the beats | 16 ms | 13 ms or less | none of the 46 |

As a test I gave the 43 fitting songs a wrong tempo (5 variants, -7% to +11%): 213 of 215 wrong grids were refused. A grid that is half a beat off can't be recognized this way when the song has many hits between the beats (16 of 43 were accepted).

**Songs where the grid didn't fit:**

- **LoVibe:** the tracker jumps between two tempos (gaps of 0.10 to 0.66 s). All 59 cuts stay.
- **stillloveyou:** only 3 beats have a hit. All 6 cuts stay.
- **STRUCT:** no beats tracked. Both cuts stay.

## Step 2: quiet snares

A beat that has no cut after step 1 takes its loudest hit labelled only snare (`S`, `S*`) when it reaches the song's snare limit. That is the rule of the song limit (P90 - 4 dB, never below -12), measured on the snare-only hits alone. The cuts read `yes (quiet snare)`. The limit also applies below an explicit `--min-level-db`.

Added (cut time, level in dB):

- **Sleepwalker20** (+1, limit -7.6 dB): 3.18 (-6.6)
- **Kanye West - Can_t Tell Me Nothing** (+10, limit -12.0 dB): 7.53 (-9.2), 10.53 (-9.7), 13.53 (-10.5), 16.53 (-10.4), 19.53 (-10.0), 21.03 (-10.3), 24.04 (-9.3), 25.53 (-10.0), 27.03 (-10.1), 30.03 (-8.9)
- **Signals (super slowed)** (+17, limit -9.4 dB): 11.74 (-8.3), 13.19 (-8.7), 13.91 (-7.2), 14.63 (-7.6), 15.35 (-9.3), 16.08 (-8.1), 16.80 (-8.1), 18.25 (-7.3), 18.97 (-8.2), 19.69 (-8.2), 20.41 (-7.6), 21.14 (-6.8), 22.58 (-8.0), 23.30 (-5.0), 24.03 (-7.6), 24.75 (-5.7), 25.47 (-5.5)
- **VYZEE - SOPHIE** (+6, limit -12.0 dB): 0.67 (-9.9), 1.22 (-11.1), 2.32 (-9.5), 2.88 (-10.5), 3.43 (-9.7), 5.63 (-9.2)
- **redrum** (+1, limit -9.5 dB): 10.57 (-5.5)

Not on your list: the other 4 snares of Can't Tell Me Nothing, the whole snare pattern of Signals (super slowed), and one snare each in Sleepwalker20 and redrum. The redrum one is a beat `SONG_LIMIT_REPORT.md` lists as missed.

## Checks

- Tests: 750 passed, 32 of them new.
- Without the flag, the full `--debug` output of all 46 songs and of the 3 `*_perfect` presets is byte-identical to `main`. The baseline fixtures are untouched.
- The 15 videos in `output/review6/` have the same cut lists as the dry runs. In the frames, every cut is there and within 1 frame. Hyper Spoiler shows 2 more jumps (15.20 and 21.13 s), where a clip loops in the stretch without cuts.

## Still unsolved

- **Syncopated songs lose loud kicks.** The kicks fall between the beats, so the rule removes them although they carry the groove: redrum 31 to 13, Holla20 12 to 5, Kodak Black 48 to 23, DarkFanYe20 39 to 23, Lacrim 48 to 28.
- **Slow grids.** In 4raws20, ICEGERGERT30, Killaz and Can't Tell Me Nothing the tracked beats are 0.76-0.92 s apart. If you feel the beat twice as fast there, half of the main beats are missing: Killaz goes from 44 to 14 cuts, ICEGERGERT30 from 53 to 26.
- **LoVibe gets nothing from this mode**, because its beats aren't tracked well.
- **Stay With Me 6.03-8.23 s** has no cut now. The beats there have no hit within 70 ms: the double hits at 6.93/7.06 and 8.05/8.17 come at least 118 ms before the beat.
- **Few examples for the fit test:** only 3 songs don't fit, so its limits are less certain than the rest.
