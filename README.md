# Beat Sync Engine

**Demo:** [docs/demo.mp4](docs/demo.mp4)

Give it a song and a folder of video clips, and it cuts the clips to the music: each cut lands on a
kick or snare hit. It runs from the command line and either renders an MP4 or exports the cut points
as markers for DaVinci Resolve, Final Cut Pro (FCPXML) or After Effects.

## Install

Needs Python 3.12 and `ffmpeg`/`ffprobe` on `PATH`.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # core engine
.venv/bin/pip install -r requirements-ai.txt   # Demucs + Beat This! (needed for --auto, CPU-only torch)
```

The core runs without `requirements-ai.txt`. If an AI flag needs a missing package, the engine prints
an install hint.

## Usage

```bash
# 1. Automatic: stems, beat tracking, kick/snare hits, renders the video
.venv/bin/python main.py --audio song.mp3 --clips-dir clips/ --output output/edit.mp4 --auto

# 2. A saved tuning preset (explicit flags override preset values)
.venv/bin/python main.py --preset presets/thug_perfect.yaml --audio song.mp3 --clips-dir clips/ --output output/edit.mp4

# 3. Markers only, for DaVinci Resolve (markers.edl) / After Effects (import_markers.jsx), no render
.venv/bin/python main.py --audio song.mp3 --auto --export-markers output/markers --timecode-start 01:00:00:00
```

Other useful options: `--dry-run --debug` prints the cut table without rendering. `--click clicks.wav`
writes a click track so you can check the timing by ear. `--style fast|medium|smooth` sets how dense
`--auto` cuts. `--save-preset FILE.yaml` saves the current tuning. In Resolve, `timeline.fcpxml`
(File > Import > Timeline) brings in the song with one marker per frame; `--marker-paths relative`
writes the song's path relative to the export folder. Run `main.py --help` for the full list.

### `--auto` defaults

Plain `--auto` cuts on every loud kick and snare of the song and ignores the beat grid: where there is
a hit there is a cut, where there is none there is no cut. It is the same as

```bash
--auto --mode spikes --analyze-on drums --hits kick,snare --min-interval 0 --min-level-db -5 \
       --snap-to-onset 40 --lead-frames 2 --match-snares --steady-hits
```

with one difference: the level limit follows the song. When its own loud kicks and snares sit below -1 dB on
the drums stem (one much louder spike can push all the others down), the limit is 4 dB under them instead of
-5, but never lower than -12.

It prints a table showing each value, including the level limit really used, and the reason for it.

Anything you set yourself, on the command line or in a preset, overrides the automatic value:

- `--min-level-db -8` lets quieter hits through; `-3` keeps only the loudest. It replaces the per-song limit.
- `--hits kick` cuts on kicks only. `--hits off` cuts on every loud onset of the drums stem.
- `--detect-808` also counts 808 kicks, which Demucs puts in the bass stem (off by default in every mode).
- `--no-match-snares` turns off a check that is on here: a hit whose sound clearly matches the song's own
  snares or claps better than its hats counts as a snare, even slightly below the level limit (debug label `S*`).
- `--no-steady-hits` turns off another check that is on here: where no cut falls for 2.5 s or more, at least 5
  evenly spaced loud hits that are no kick or snare (a hat that carries the beat alone) get cuts too. Fast hat
  patterns don't, and an empty step never does.
- `--skip-doubles pickup`, `repeat` or `pickup,repeat` (off by default) makes one cut out of a double hit.
  `pickup` drops a kick up to 0.2 s before a snare; `repeat` drops a kick 0.2-0.32 s after another kick. Three or
  more cuts less than 0.2 s apart are a roll and stay.
- `--main-beats` (off by default) cuts only on the song's main beats. Of the hits `--auto` cuts on, it keeps the
  ones within 70 ms of a tracked beat, the loudest one per beat, and whole rolls (4 or more hits up to 0.2 s apart).
  A constant offset between the tracked beats and the hits is corrected first. Cuts stay on the real hit, and a
  beat without a hit gets no cut. A beat without a cut can also take a quieter snare, down to a limit from the
  song's own snares (never below -12 dB). When the tracked beats don't fit the song, all `--auto` cuts stay and
  the reason is printed. `--debug` shows the removed hits as `no (off beat)`.
- `--cut-808` (experimental, off by default) gives every struck 808 in the bass stem its own cut, for songs
  whose kicks are 808s. Slides and swells of a held 808 give no cut; `--debug` lists every candidate. A kick in
  the drums stem that is only the 808 still ringing (nothing starts there in the full mix) gets no cut. In songs
  with a melodic 808 bass line it adds a cut on most notes.
- `--intro-beats` (experimental, off by default, needs `--cut-808`) also cuts on the beat of a drumless intro that
  leads into the first 808: real onsets with a strong low end, one of the song's 808 gaps apart, judged by the
  loudness of their own section. It does nothing when drums come before the first 808.
- `--strict-snares` (experimental, off by default) also turns snare labels into hats in songs whose hats vary a lot.

**Beat-grid mode:** `--auto --mode beats` cuts on the tracked beats instead: Beat This! tracker, Demucs
drums stem as the gate source, section density, `--hits kick,snare --subdivide 4`, 40 ms onset snap, a
2-frame lead, and a tempo and minimum interval derived from the song. Options that only work on the grid
(`--style`, `--subdivide 2` and up, `--beat-step 2` and up, `--density auto`, `--cut-on downbeats`) select
it when you don't pass `--mode`.

## How it works

1. **Demucs** (htdemucs) splits the song and keeps the **drums stem**. Stems are cached in `.cache/stems/`.
2. Every onset of the drums stem is a candidate; the ones quieter than the level limit are dropped.
   (With `--mode beats`, the candidates are the **Beat This!** beats subdivided into 16th notes.)
3. Each onset is labelled **kick / snare / hat** from per-song relative band energy
   (`src/drum_hits.py`). A hat over a low end that is still ringing is not a kick, and a hit that sounds
   like the song's own hats rather than its backbeat snare is a hat. In a fast kick roll the low end never
   drops, so there each new knock marks a kick. A candidate is kept only if it has
   its own kick or snare hit.
4. Kept cuts snap to their hit and then move **2 frames earlier**, so the new shot is on screen when
   the hit lands. Cut frames are `round(t * fps)` from absolute time, so the timing never drifts.
5. Clips are cut and joined with ffmpeg, reading from proxies cached in `.cache/proxies/`.

## Results

The beat-grid mode was tested on 18 songs and rated by ear: most score **8-10/10**. Hand-tuned configs
rated perfect are in `presets/*_perfect.yaml`. `tests/test_baselines.py` pins their output.

## Known limitations

- The level limit is one number per song, not per section: hits in a quiet intro can fall below it (`--intro-beats` helps only in songs whose first cut is an 808).
- 808 kicks get cuts only with `--cut-808` (or `--detect-808` on the beat grid), and only on a new attack: a held or gliding 808 gives no cut.
- In `--mode beats`, the section density filter can skip hits in quiet intros.
- Claps that look like hi-hats in the drums stem (no mid band) stay hats.
- Fast, soft rolls are missed.

## Roadmap

- Web app: upload a song and clips, preview the cuts, download the edit.
- Evaluation: more hand-annotated songs in `eval/annotations/` and scoring with `eval/run_eval.py`.

## Development

```bash
.venv/bin/pytest
```

Tests generate small synthetic audio. Baseline tests that need real songs in `input/` are skipped
when the files are missing. `spec.md` describes the architecture and CLI.
