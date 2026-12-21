# Overnight Report: cut-placement fixes

Branch `overnight-fixes` (from `main`, not pushed).

| Task | Commit | Status |
|------|--------|--------|
| 1 Density drops real hits | `dcd46e1` | **reverted** in `1272af3` |
| 2 Fast soft rolls | `c07be71` --hits: grid points with no hit take a free hit of a fast regular roll | kept |
| 3 Deathwish lone kicks | `cda2929` | **reverted** in `f9b4916` |
| 4 stillloveyou | `9f6355b` 808 kicks: a second low attack < 90 ms into a note is the same note | kept |
| 5 FCPXML / Resolve | `9f95689` merge same-frame markers, `--marker-paths absolute\|relative` | kept |

Fixes 1 and 3 were reverted on request: against `main`, the branch now only changes cuts through the roll fix and the 808-double fix.

**Hard rules**
- Beat detection is untouched: no change to the trackers, the beat/downbeat grid, `--subdivide` or the density plan. The roll fix changes which drum hit a grid point may take (`_assign_hits` in `src/audio_analyzer.py`); the 808 fix changes 808 *hit* classification in `src/drum_hits.add_808`.
- `presets/thug_perfect.yaml`, `daynight_perfect.yaml`, `why20sec_perfect.yaml` (and plain `--auto` on thug/daynight): full `--dry-run --debug` output is **byte-identical** to `main`, rechecked after the reverts.
- No cut is removed by grid steps, min-interval or spacing. The roll fix only adds cuts; the 808 fix removes cuts that sat less than 90 ms after another cut on the *same* 808 note.
- Tests: **606 passed** (598 on `main`, 8 new for the kept fixes).

How I checked: dry runs (`--auto --dry-run --debug`) of all 29 songs in `input/` plus the 3 perfect presets, on `main` and on the branch, diffed grid point by grid point.

## Reverted

- **1. Density drops real typed hits:** with `--hits`, density never dropped a point that had its own kick/snare. It added 70 cuts across 10 songs (ICEGERGERT intro kicks, pursuit snares, Deathwish/nyha intro 808s). Reverted, so quiet sections are thinned by `--density auto` exactly as on `main`. Holla and missing were never affected (single density section, no `no (density)` rows).
- **3. Deathwish lone kicks:** a beat with no hit took a free kick 40-60 ms away (`K~`). It added 34 cuts (Deathwish 18, kaw 6, REMIX1MIN 5, REMIX30 3, Don't Like 1) and, in kaw, made min-interval drop one K808 cut at 28.973. Reverted, so Deathwish's post-drop beats (kicks 41-56 ms before the beat) are `no hit` again, as on `main`.

---

## 2. Fast soft rolls missed (Don't Like 1.6-3.7 s)

**Cause:** the hits were detected and classified correctly: an `S` roll every 0.151 s, which is a 6th of the tracked 0.91 s beat (triplets). The 16th grid has points every 0.227 s, so the reported grid points at 2.160, 2.600, 3.055 and 3.525 are 65-85 ms from the nearest roll hit, outside the ±40 ms window. That gives `no hit`, and the Hit column is empty because nothing is in the window.

**Fix (`_assign_roll_hits`):** a live grid point with *no* eligible hit at all may take the closest unclaimed chosen-type hit, under three conditions:
- it lies closer to this point than to the neighbouring grid points;
- it belongs to a regular roll: at least 3 consecutive chosen-type hits whose gaps differ by at most 1.3x;
- the roll is faster than 0.9x the local grid step.

These cuts snap to the hit as usual, and the debug label gets a `~` (`S~`).

**Results:** Don't Like 26 → 30. All four reported points now cut on roll snares (2.232, 2.534, 2.990, 3.593 hit times). Why20sec 57 → 58 (`S~` at 20.33). No other song was affected.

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
- stillloveyou 34 → 31: the three stutter cuts (17.496, 25.696, 26.866) are gone. The remaining close pair, 16.707/16.768, is two real drums-stem kicks (a flam).
- nyha: same 45 cuts; 8.275 → 8.243 and 8.777 → 8.745 move onto the note's first attack. Why20sec: 0.708 → 0.659, same reason.
- jessie, jesss1min, daynight1min, IVOXYGEN20, kaw, pursuit, REMIX1MIN, REMIX30: identical cut lists, only labels of dropped grid points change.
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

| Song | main | branch | Change |
|------|------|--------|--------|
| Don't Like20 | 26 | 30 | +4 roll `S~` (2.165, 2.467, 2.923, 3.527) |
| stillloveyou | 34 | 31 | −3 808 doubles (17.496, 25.696, 26.866) |
| Why20sec | 57 | 58 | +1 roll `S~` (20.329); 808 cut 0.708 → 0.659 |
| nyha20 | 45 | 45 | 808 cuts 8.275 → 8.243, 8.777 → 8.745 |

Every other song (25 songs plus the 3 `P_*` presets) has the same cut list as `main`. daynight1min, IVOXYGEN20, jessie, jesss1min, kaw, pursuit, REMIX1MIN and REMIX30 differ only in debug labels or gaps of dropped grid points.

**Uncut kick/snare hits** (drums-stem K/S hits with no cut within 70 ms, current classifier): Don't Like 11 → 7; Deathwish 44, nyha 23, ICEGERGERT 7, stillloveyou 9, Onemorehour 6, Holla 1, missing 0 (unchanged).

**Eval** (`eval/run_eval.py`, Why20sec, a machine-made `baseline, needs manual review` annotation): `preset-why20sec` stays 1.000. `auto-medium` 0.598 → 0.574, `auto-smooth` 0.452 → 0.409. That annotation is the preset's own output, so this only measures agreement with it. The difference comes from the roll cut at 20.33 s and the 808 cut moving 49 ms earlier onto the note's first attack.

## Previews

`output/overnight/<song>.mp4` (`--auto --preview`, clips from `input/`) with the run's `--debug` log as `<song>_debug.txt`.

Re-rendered after the reverts: Deathwish20, Don_t_Like20, ICEGERGERT30, jessie, kaw, nyha20, still_feel, stillloveyou. All exit 0, and each render's cuts match its dry run.

Not re-rendered: jesss1min, melisse20, Onemorehour25, pursuit, REMIX1MIN, REMIX30, Why20sec still show the earlier code, including the reverted fixes.

## Not fixed, and why

- **stillloveyou's beat grid** (no beats before 6.8 s, tempo jump, spurious short beats): beat detection is off-limits. Hits in 0-6.8 s get no cut because there is no grid point there.
- **Don't Like: the other roll hits:** a triplet roll has 6 hits per beat but the grid has 4 points, so 7 kick/snare hits in the song stay uncut. Adding cuts with no grid point would break "one grid point, one cut".
- **Melodic 808 lines:** no rule I found tells a new 808 note from a pitch change; only the double-trigger was fixable.
- **Quiet-intro hits and Deathwish's lagging grid:** back to `main` behaviour after the reverts of fixes 1 and 3.
- **Resolve 20 import itself:** verified against the DTD, not in the application.
