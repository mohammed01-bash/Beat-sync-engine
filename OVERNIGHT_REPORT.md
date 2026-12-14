# Overnight Report: Roadmap Steps 1-4

Branch: `overnight/roadmap-1-4` (pushed after each step; `main` untouched, no force-push, no history rewrite).

| Step | Commit |
|------|--------|
| 1 Presets | `Add --preset/--save-preset YAML presets and presets/why20sec.yaml` |
| 2 Faster workflow | `Add proxy cache (--no-cache, --cache-dir) and --click cut-click track` |
| 3 Clip continuity | `Clip continuity by default with --min-clip-remain; --restart-clips for previous behavior` |
| 4 Editor export | `Add --export-markers (CSV, EDL, FCPXML 1.9, JSON + After Effects script) and --timecode-start` |

**Tests: 242 passed** (`.venv/bin/pytest -q`). There were 133 at the start, so 109 are new. All existing flags and defaults still work. The only change to existing tests is in `tests/test_video_builder.py`: those tests now pass `restart_clips=True`, because they pin the previous clip-planning behavior, which is still available (see step 3).

No full videos were rendered. Checks used pytest, `--dry-run`, `--click`, `--export-markers` on `input/Why20sec.mp3`, and tiny synthetic clips/audio (1-2 s, 320x240 to 854x480) generated inside the tests.

---

## Step 1: Presets

**What was done**
- `--preset FILE.yaml` loads any CLI option from a YAML mapping.
- `--save-preset FILE.yaml` writes the current options.
- Added `presets/why20sec.yaml`: `mode: beats`, `start-bpm: 175`, `min-level-db: -12.7`, `beat-offset: -0.06`, `seed: 42`.

**Design decisions**
- Preset values are applied as argparse defaults (`parser.set_defaults`). Any flag you type explicitly therefore beats the preset, wherever it appears on the command line. `--min-interval 0` always wins.
- Keys are flag names without `--` (`start-bpm`). `--start-bpm` and `start_bpm` are accepted too.
- Preset values are converted and validated exactly like typed values: types, choices and range checks such as `min-energy` 0-1. Unknown keys, bad YAML, a non-mapping file and nested `preset:` all produce a clear error.
- All boolean flags (`--shuffle`, `--debug`, `--dry-run`, `--preview`, `--snares`) now also have a `--no-…` form. Without it, a preset that sets `shuffle: true` could not be switched off from the CLI. The plain flags behave exactly as before.
- `--save-preset` saves only tuning options, in flag order, and leaves out unset (`null`) values. It skips per-run options (`audio`, `clips-dir`, `output`, `dry-run`, `click`, `export-markers`) so one preset can be reused across songs.
  - Without `--audio`, it saves and exits.
  - With `--audio`, it saves and the run continues.
- A preset *may* still contain `audio`, `clips-dir` or `output`. Relative paths are resolved from the working directory.
- New dependency: **PyYAML** (installed into `.venv` with pip, no sudo; listed in `spec.md` Tech Stack). The repo has no requirements file, so the next fresh setup needs `.venv/bin/pip install pyyaml`.

**Known limitation:** there is no CLI way to *unset* a value-type option that a preset sets (for example, to remove `seed: 42` and get an unseeded, unshuffled order). Use another preset, or `--save-preset` a copy and edit it.

## Step 2: Faster workflow

### a) Proxy cache
- Before rendering, each source clip is transcoded once into `.cache/proxies/` at the output size and fps (854x480 / 480x854 with `--preview`). Segments are then cut from the proxies.
- `--no-cache` restores direct-from-source rendering.
- `--cache-dir` changes the folder (added because it was cheap).
- `.cache/` is git-ignored.
- **Reuse rule:** the proxy is reused only while the source's size *and* mtime match the stamp saved next to it (`<proxy>.json`). If either changes, the proxy is re-encoded in place.
- **File naming:** the name includes the stem, format, fps, full/preview and a hash of the absolute path plus format. Changing the resolution or fps, or using the same file name in another folder, gives a separate proxy.
- **Encode settings:** video only, `yuv420p`, x264 `veryfast` at CRF 16 (near-transparent), with a one-second GOP so segment seeks are fast and frame-accurate. Previews use `ultrafast` at CRF 23.
- **Same look as before:** proxies use the same center-crop filter and metadata stripping as the segments.
- **Interrupted encodes:** each encode is written to `*.partial.mp4` and renamed when done, so an interrupted encode is never reused.
- **Library default:** `build_video(cache_dir=None)` still renders straight from the sources. The CLI turns the cache on by default (`.cache/proxies`). Tests always use a `tmp_path` cache.
- **Trade-off:** full-quality renders now encode twice (proxy at CRF 16, then segments at CRF 20). The quality loss should be negligible. Use `--no-cache` if you want the old single encode.

### b) `--click FILE.wav`
- Writes the song with a 20 ms, 2 kHz decaying click at every interior cut time, as 16-bit WAV at the song's own sample rate and channel count.
- The song is lowered by 6 dB so song plus click can never clip.
- Clicks are placed at the analyzed cut times (after `--beat-offset`), not snapped to frames.
- With `--click` and neither `--clips-dir` nor `--output`, the run stops after analysis and prints the cut list. On `Why20sec.mp3` this took about 3.4 s.
- With both `--clips-dir` and `--output`, it renders as well. Passing only one of them is an error, as before.

## Step 3: Clip continuity (new default)

`plan_segments` keeps a cursor for each clip. For every slot it walks the playlist from the position after the previous pick. It takes the first clip that has at least the segment length left **and** at least `--min-clip-remain` left (default 0.3 s), and continues that clip from its cursor. Clips that don't qualify are skipped. When no clip has enough left, cursors wrap to 0. If no clip is long enough even from 0, one clip is looped, as before.

`--restart-clips` gives the previous behavior unchanged: strict round-robin, where a clip whose remainder is too short restarts from 0.

**Design decisions (please review)**
1. **"Old behavior" means the pre-roadmap planner.** That planner already kept a cursor, but restarted a clip in place when its remainder was too short. That is what `--restart-clips` reproduces, so existing renders can be reproduced exactly.
2. **No back-to-back repeats.** With two or more clips, the clip that just played is never picked for the next slot. Continuing the same clip would make the cut invisible, which defeats beat-syncing. Consequences:
   - If every *other* clip is used up, those clips wrap to 0 while the clip that just played keeps its cursor. Example: clips A = 2.5 s and B = 10 s with 1 s segments give A0 B0 A1 B1 **A0 B2**, rather than resetting B or showing B twice in a row.
   - The previous clip is reused only when no other clip can cover the slot even from 0.
   - After a reshuffle (`--shuffle`/`--seed`), the new order never starts with the clip that just played.
3. `--min-clip-remain` must be finite and `>= 0`. With `0`, tails are used right down to the segment length.

## Step 4: Export for editors

`--export-markers DIR` writes five files: `markers.csv`, `markers.edl`, `timeline.fcpxml`, `markers.json` and `import_markers.jsx`. It works with `--dry-run`, or on its own without `--clips-dir`/`--output` (then nothing is rendered).

**Timing rules (all formats)**
- Frames use the renderer's own rounding, `round(t * fps)` at `--fps`, so markers land on exactly the frames where the video cuts. Python rounds exact half-frames to even, the same as the renderer.
- Timecodes are non-drop `HH:MM:SS:FF`.
- `level_db` and `bass` come from the analyzer's debug rows. Debug mode is turned on automatically for the export; the table is still printed only with `--debug`/`--dry-run`.

**The five files**
- **CSV:** `time_s, timecode, type, level_db, bass`. Each drop adds a `drop_start` row and a `drop_end` row, with empty level and bass.
- **EDL:** CMX3600 in the layout Resolve uses for timeline markers. Each marker is one event followed by a marker line, `|C:ResolveColorBlue |M:Cut 001 |D:1`. Drops are red markers spanning the section.
- **FCPXML 1.9:** contains:
  - a format matching the output resolution and fps;
  - an audio-only asset pointing at the song (`file://` URI);
  - one sequence holding the song clip, with a marker per cut (1 frame, with a level/bass note) and per drop (lasting the whole section).
  
  All times are exact `N/fps s` values. Markers at or past the song's last frame are dropped.
- **JSON + JSX:** `import_markers.jsx` is an ExtendScript script (ES3-compatible, with a JSON fallback via `eval`). It reads `markers.json` from its own folder, or asks you to pick it.
  - If layers are selected, it adds layer markers at `layer.startTime + t`.
  - Otherwise it adds comp markers (needs AE 17.1 or newer).
  - All markers go in one undo group. Drops get their duration and a red label.

**Extra flag:** `--timecode-start` (default `00:00:00:00`). Resolve timelines start at `01:00:00:00` by default, and an EDL marker import only lines up when the start timecodes match. Pass `--timecode-start 01:00:00:00` for a default Resolve timeline. `time_s` is always measured from the start of the song.

**Drop markers** use the analyzer's drop intervals (snapped to the beat, before `--beat-offset`). Cut markers include the offset, so they match the video cuts.

**Validation:** tests parse the FCPXML with `xml.etree` and check:
- version, format, asset, sequence and clip references;
- that every marker start is on a frame boundary and has the expected value;
- drop durations and the `--timecode-start` offset;
- the EDL column layout and timecodes at 24/25/30/60 fps;
- CSV rows and JSON contents.

`node --check` confirms the JSX parses as JavaScript. The JSX was **not** run inside After Effects, and the imports were **not** tried in Resolve or Final Cut, because neither is available here.

---

## How to try each feature

The clips are the `.mp4` files in `input/`. Steps 1 and 2b run in a few seconds and render nothing.

```bash
# 1. Presets: dry run with the tuned preset; explicit flags override it
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --dry-run
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --beat-offset -0.04 --dry-run
#    save the effective options (no --audio: save only)
.venv/bin/python main.py --preset presets/why20sec.yaml --min-interval 0.2 --save-preset presets/my_tweak.yaml

# 2b. Click track: listen for sync, no video
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --click output/why_click.wav

# 2a. Proxy cache: first preview builds 480p proxies in .cache/proxies/, the second run reuses them
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_preview.mp4 --preview
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_preview.mp4 --preview
#     render straight from the sources (old path)
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_nocache.mp4 --preview --no-cache

# 3. Clip continuity (default) vs the previous behavior
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_cont.mp4 --preview
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_cont.mp4 --preview --min-clip-remain 0.5
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --clips-dir input --output output/why_restart.mp4 --preview --restart-clips

# 4. Editor markers (no render); use 01:00:00:00 for a default Resolve timeline
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --dry-run --export-markers output/why_markers
.venv/bin/python main.py --audio input/Why20sec.mp3 --preset presets/why20sec.yaml --dry-run --export-markers output/why_markers_resolve --timecode-start 01:00:00:00
#    drops mode also exports drop sections
.venv/bin/python main.py --audio input/Why20sec.mp3 --mode drops --dry-run --export-markers output/why_drops
```

**Importing the markers**
- **Resolve, EDL:** select the timeline, then *Timeline > Import > Timeline Markers from EDL…* and pick `markers.edl`. The timeline's start timecode must match `--timecode-start`.
- **Resolve or Final Cut, FCPXML:** *File > Import > Timeline…* (Resolve) or *File > Import > XML…* (FCP) and pick `timeline.fcpxml`. This creates a timeline of the song with the markers on the audio clip.
- **After Effects:** keep `markers.json` and `import_markers.jsx` in the same folder. Open the comp, optionally select the audio layer, then *File > Scripts > Run Script File…* and pick `import_markers.jsx`.

## Unfinished / to verify

- **Not checked in the real apps:** Resolve, FCP and After Effects imports are covered only by file-level tests. Please try one import of each.
- **Not measured:** the proxy-cache speed-up on the 4K/50 fps clips, since no full render was allowed.
- **`--seed` in a preset implies shuffle,** and no CLI flag can remove the seed again (see Step 1).
- **EDL event numbers** use 3 digits and grow to 4 past 999 markers. Strict CMX3600 readers may reject that; Resolve is expected to accept it, but this was not tested.
- **CLAUDE.md:** none of the requests conflicted with it. No attribution or "generated by" text was added to commits, files or outputs, and all Python and test runs used `.venv/bin/python` / `.venv/bin/pytest`. `CLAUDE.md` gained a short "Project Notes" section (presets, media, proxy cache, clip planning, marker export); its existing rules are unchanged.
