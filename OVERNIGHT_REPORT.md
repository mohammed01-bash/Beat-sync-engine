# Overnight Report: cut-placement fixes

Branch `overnight-fixes` (from `main`, not pushed). One commit per task:

| Task | Commit |
|------|--------|
| 1 Density drops real hits | `dcd46e1` --hits: density never drops a point that has its own chosen-type hit |
| 2 Fast soft rolls | `c07be71` --hits: grid points with no hit take a free hit of a fast regular roll |
| 3 Deathwish lone kicks | `cda2929` --hits: a beat with no hit takes a lone free kick up to 60 ms away |
| 4 stillloveyou | `9f6355b` 808 kicks: a second low attack < 90 ms into a note is the same note |
| 5 FCPXML / Resolve | `9f95689` merge same-frame markers, `--marker-paths absolute\|relative` |

**Hard rules, checked after every fix**
- Beat detection is untouched: no change to the trackers, the beat/downbeat grid, `--subdivide` or the density plan. Every change is in which drum hit a grid point may take (`_assign_hits` and `_apply_density` in `src/audio_analyzer.py`). Task 4 changes 808 *hit* classification in `src/drum_hits.add_808`, not the beat grid.
- `presets/thug_perfect.yaml`, `daynight_perfect.yaml`, `why20sec_perfect.yaml` (and plain `--auto` on thug/daynight): full `--dry-run --debug` output is **byte-identical** to `main`, compared after each fix. `tests/test_baselines.py` and `tests/test_perfect_preset_regression.py` also pass.
- No cut is removed by grid steps, min-interval or spacing. The fixes only add cuts, apart from task 4, which removes cuts that sat 50-75 ms after another cut on the *same* 808 note.
- Tests: **612 passed** (598 at the start, 14 new). Every fix has tests that fail without it.

How I checked: dry runs (`--auto --dry-run --debug`) of all 29 songs in `input/` plus the 3 perfect presets, run before and after every fix and diffed line by line, plus `tools/compare_cuts.py`-style per-hit inspection of the drums stem.

---

## 1. Density filter dropped real typed hits

**Cause:** `--density auto` runs before `--hits`. In `low` sections it removes every sub point (and every 2nd beat in `half`), even ones carrying a kick/snare. ICEGERGERT's intro has its syncopated kick on the `+3` 16th, and all six were dropped as `no (density)`.

**Fix:** with `--hits`, a grid point that has its own chosen-type hit within the hit window is never dropped for density. Eligibility is the same as in the hit assignment, so sub points still need a hit above `--hit-strength-percentile`. Hat-only points are still thinned. Density still thins every other point.

**Results:** ICEGERGERT +6 (all `K+H` on the intro's `+3` kicks), pursuit +12 (snares on beats dropped by `half`), Deathwish +16 and nyha +21 (intro K808s), still_feel +5, jessie +2, jesss1min +4, melisse/Onemorehour +1 each.

**Holla and missing:** with the current code neither song has any `no (density)` row. Each is detected as a single section, so density keeps every point. Their intro `no hit` rows have no drums-stem onset at all (level -40 to -59 dB). A scan of each song's kick/snare hits finds every one cut, except Holla's hit at 0.003 s, which is before the first beat. Whatever you saw there came from an earlier run or code version; both songs are unchanged by this branch.

## 2. Fast soft rolls missed (Don't Like 1.6-3.7 s)

**Cause:** the hits were detected and classified correctly: an `S` roll every 0.151 s, which is a 6th of the tracked 0.91 s beat (triplets). The 16th grid has points every 0.227 s, so the reported grid points at 2.160, 2.600, 3.055 and 3.525 are 65-85 ms from the nearest roll hit, outside the ±40 ms window. That gives `no hit`, and the Hit column is empty because nothing is in the window.

**Fix (`_assign_roll_hits`):** a live grid point with *no* eligible hit at all may take the closest unclaimed chosen-type hit, under three conditions:
- it lies closer to this point than to the neighbouring grid points;
- it belongs to a regular roll: at least 3 consecutive chosen-type hits whose gaps differ by at most 1.3x;
- the roll is faster than 0.9x the local grid step.

These cuts snap to the hit as usual, and the debug label gets a `~` (`S~`).

**Results:** Don't Like 26 → 30. All four reported points now cut on roll snares (2.232, 2.534, 2.990, 3.593 hit times). Why20sec +1 (`S~` at 20.33). No other song was affected.

## 3. Deathwish post-drop lone kicks

**Cause:** from 17.26 s on, every beat has its kick 41-56 ms *before* it, so every beat said `no hit`. The Beat This! grid consistently lags the kicks.

**Fix (`_assign_lone_kicks`, targeted, not a `--snap-to-onset` change):**
- It applies only to a beat or downbeat (not a sub point) that has no eligible hit at all.
- Such a beat may take a kick that no other point claimed, up to 60 ms away, provided the kick is closer to it than to its neighbouring grid points.
- The label is `K~`.
- It only runs with a hit window of at least the default 40 ms; an explicitly narrower `--snap-to-onset` is respected.

**Results:** Deathwish 62 → 80, with all 18 new cuts on post-drop beats. kaw +5, REMIX1MIN +5, REMIX30 +3, Don't Like +1, all kicks or K+S 40-60 ms off their beat. In kaw, one new beat K+S outranked a weaker K808 on the preceding 16th under the existing min-interval rule.

## 4. stillloveyou: cuts not in rhythm after the 808 fix

Findings:
1. **Erratic Beat This! grid (confirmed, not fixed):**
   - no beats at all before 6.82 s;
   - ~0.51 s beats (118 BPM) from 8.3-16 s, then ~0.39 s (154 BPM);
   - spurious 0.14-0.22 s beats at 16.0, 18.5, 19.9, 20.2 and 25.1 s;
   - downbeats 0.16-2.1 s apart (bar sizes 1-5 beats).
   Fixing this means changing beat detection, which the rules forbid.
2. **808 notes counted twice (fixed):** the drums stem is almost empty here (−40 to −50 dB), so nearly every cut is a bass-stem 808. 10 notes fired the low-band attack detector twice, 55-78 ms apart, because the 808's low end swells in two steps. That produced cut pairs like 17.444/17.496, 25.647/25.696 and 26.790/26.866. Without the duplicates, the 808 attacks fall on a steady ~0.385 s pulse with syncopation.
3. **"Melodic 808 note changes":** the pitch at each attack changes on almost every note, as in any trap 808 line. Pitch can't separate a note change from a new hit, so I found no safe rule. Sustained or gliding notes without a new attack already give no kick (existing `low_attacks` rule).

**Fix:** in `add_808`, a low attack less than 90 ms after the attack that started the previous note is the same note and is skipped. 90 ms keeps real 808 notes a 16th apart up to ~166 BPM.

**Results:**
- stillloveyou 37 → 34: the three stutter cuts are gone. The remaining close pair, 16.707/16.768, is two real drums-stem kicks (a flam).
- Other songs: nyha and Why20sec cuts move 30-50 ms earlier, onto the note's first attack. jessie and jesss1min each lose one swell-only cut.
- Songs with no 808 changes (thug, daynight) still get the untouched drums-only result.

## 5. FCPXML for DaVinci Resolve 20

**Checked:**
- Exports (30/24/25 fps, `--timecode-start 01:00:00:00`, drops + sections, a path with a space) validate against Apple's **FCPXML 1.9 DTD** with lxml. The same documents also validate as 1.10 and 1.11. The DTDs came from the CommandPost repository and are not committed.
- Frame rates: `frameDuration 1/fps s`, and every marker/duration is an `N/fps s` rational on a frame boundary. `tcStart`/clip `offset` match `--timecode-start`, with NDF. `--fps` is an integer and `--resolution` only allows 1920x1080/1080x1920, so NTSC rates (23.976/29.97) can't be exported; that would need a `1001/30000s` format.

**Fixed:**
- **Same-frame markers:** a cut on a downbeat, or a drop/section starting on a cut, used to produce 2 markers on one frame (8-11 per file in my exports). Resolve keeps one marker per frame, so the others were lost on import. They are now one marker: `Cut 003 / Bar 001`, notes joined with `; `, longest duration kept. CSV/EDL/JSON are unchanged.
- **`--marker-paths {absolute,relative}`:**
  - The default `absolute` writes the `file://` URI, as before.
  - `relative` writes a percent-encoded path relative to the export folder, e.g. `../my%20song.mp3`, falling back to absolute when none exists.
  - It's a per-run option, not saved by `--save-preset`.

**Not verified:** I couldn't open the files in Resolve 20 itself (no Resolve on this machine). FCPXML 1.9 is within what Resolve imports. Resolve may ask to relink a relative path; the markers import either way.

---

## Cut counts per song (`--auto`, dry run)

| 4raws20 | 18 | 18 | 18 | 18 |
| addiction20 | 29 | 29 | 29 | 29 |
| champagne20 | 25 | 25 | 25 | 25 |
| DarkFanYe20 | 47 | 47 | 47 | 47 |
| daynight1min | 119 | 119 | 119 | 119 |
| daynight | 48 | 48 | 48 | 48 |
| Deathwish20 | 46 | 62 | 80 | 80 |
| DEVILlie20 | 55 | 55 | 55 | 55 |
| Don_t Like20 | 26 | 30 | 31 | 31 |
| Dracula20 | 46 | 46 | 46 | 46 |
| Holla20sec | 18 | 18 | 18 | 18 |
| ICEGERGERT30 | 46 | 52 | 52 | 52 |
| IVOXYGEN20 | 32 | 32 | 32 | 32 |
| jessie | 36 | 38 | 38 | 37 |
| jesss1min | 103 | 107 | 107 | 106 |
| kaw | 92 | 92 | 97 | 97 |
| melisse20 | 42 | 43 | 43 | 43 |
| missing20 | 46 | 46 | 46 | 46 |
| nyha20 | 45 | 66 | 66 | 66 |
| Onemorehour25 | 41 | 42 | 42 | 42 |
| P_daynight | 48 | 48 | 48 | 48 |
| P_thug | 53 | 53 | 53 | 53 |
| pursuit | 74 | 86 | 86 | 86 |
| P_why20sec | 47 | 47 | 47 | 47 |
| REMIX1MIN | 116 | 116 | 121 | 121 |
| REMIX30 | 62 | 62 | 65 | 65 |
| Sleepwalker20 | 39 | 39 | 39 | 39 |
| still_feel | 34 | 39 | 39 | 39 |
| stillloveyou | 34 | 37 | 37 | 34 |
| thug | 53 | 53 | 53 | 53 |
| wherewereyou20 | 41 | 41 | 41 | 41 |
| Why20sec | 57 | 58 | 58 | 58 |

`P_*` = the perfect presets (byte-identical). daynight1min and IVOXYGEN20 have identical cut lists; only their debug labels changed.

**Uncut kick/snare hits** (drums-stem K/S hits with no cut within 70 ms, current classifier): Deathwish 44 → 10, nyha 23 → 1, ICEGERGERT 7 → 1, Don't Like 11 → 6, stillloveyou 9 → 6, Onemorehour 6 → 5, Holla 1 → 1, missing 0 → 0.

**Eval** (`eval/run_eval.py`, Why20sec, a machine-made `baseline, needs manual review` annotation): `preset-why20sec` stays 1.000. `auto-medium` drops 0.598 → 0.574 and `auto-smooth` 0.452 → 0.409. That annotation is the preset's own output, so this only measures agreement with it. The difference comes from the new roll cut at 20.33 s and the 808 cut moving 49 ms earlier, onto the note's first attack.

## Previews

`output/overnight/<song>.mp4` (`--auto --preview`, clips from `input/`) with the run's `--debug` log as `<song>_debug.txt`, for the 15 songs whose cuts changed.

All 15 rendered without errors (Deathwish20, Don_t_Like20, ICEGERGERT30, jessie, jesss1min, kaw, melisse20, nyha20, Onemorehour25, pursuit, REMIX1MIN, REMIX30, still_feel, stillloveyou, Why20sec). Every render has the same number of segments as its dry run. `tools/check_cut_timing.py` on Deathwish20 matched 80/80 cuts and on Don_t_Like20 31/31 cuts, all within 1 frame, with no unexpected cuts.

## Not fixed, and why

- **stillloveyou's beat grid** (no beats before 6.8 s, tempo jump, spurious short beats): beat detection is off-limits. Hits in 0-6.8 s get no cut because there is no grid point there.
- **Don't Like: the other roll hits:** a triplet roll has 6 hits per beat but the grid has 4 points, so 6 roll hits in the song stay uncut. Adding cuts with no grid point would break "one grid point, one cut".
- **Melodic 808 lines:** no rule I found tells a new 808 note from a pitch change; only the double-trigger was fixable.
- **Resolve 20 import itself:** verified against the DTD, not in the application.
