"""Command-line entry point for the beat-sync video engine."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import yaml

from src.audio_analyzer import (
    DEFAULT_GATE_MAIN_PERCENTILE,
    DEFAULT_GATE_PERCENTILE,
    DEFAULT_MIN_LEVEL_DB,
    DEFAULT_SNARE_AFTER_MAX,
    DEFAULT_SNARE_AFTER_MIN,
    DEFAULT_SNARE_BASS_MAX,
    DEFAULT_SNARE_BASS_MIN,
    DEFAULT_SNARE_MIN_DB,
    analyze_beats,
)
from src.ai.stems import DEFAULT_STEMS_DIR
from src.auto_settings import AUTO_SPIKES_MIN_LEVEL_DB
from src.click_track import write_click_track
from src.marker_export import export_markers, parse_timecode
from src.video_builder import (
    DEFAULT_CACHE_DIR,
    DEFAULT_MIN_CLIP_REMAIN,
    SUPPORTED_RESOLUTIONS,
    build_video,
)


# Options never read from or written to a preset (the preset machinery itself).
PRESET_META_KEYS = ("help", "preset", "save_preset")
# What --auto turns on unless the user (command line or preset) set it. The mode itself is
# resolved by ``auto_mode``; the rest of the spikes set is in ``auto_settings.adaptive_choices``.
AUTO_DEFAULTS = {"hits": "kick,snare"}
AUTO_GRID_DEFAULTS = {"subdivide": 4}  # only on the beat grid (--auto --mode beats)
HITS_OFF = ("off", "none")
AUTO_DESTS = ("mode", "start_bpm", "min_level_db", "min_interval", "beat_step")
# Per-run inputs/outputs: a preset may set them, but --save-preset leaves them out
# so a saved preset holds only tuning options and can be reused across songs.
PRESET_RUN_KEYS = ("audio", "clips_dir", "output", "dry_run", "click", "export_markers", "marker_paths")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cut and assemble video clips synchronized to the beats of an audio track.",
        epilog="Presets: --preset FILE.yaml loads any of the options above (keys are the flag "
               "names without '--', e.g. 'start-bpm: 175' or 'shuffle: true'); flags given on "
               "the command line override the preset. --save-preset FILE.yaml writes the "
               "current tuning options (everything except --audio/--clips-dir/--output/"
               "--dry-run/--click/--export-markers and the preset flags).",
    )
    parser.add_argument("--preset", metavar="FILE.yaml",
                        help="Load options from a YAML preset (e.g. presets/why20sec.yaml); "
                             "explicit command-line flags override it.")
    parser.add_argument("--save-preset", metavar="FILE.yaml",
                        help="Write the current options (preset + flags) to a YAML preset. "
                             "Without --audio it only saves and exits.")
    parser.add_argument("--audio", help="Path to the audio track (required unless only --save-preset).")
    parser.add_argument("--clips-dir", help="Directory containing .mp4/.mov/.mkv/.webm clips "
                                            "(required to render; see --dry-run, --click and --export-markers).")
    parser.add_argument("--output", help="Path of the output MP4 file (required to render; "
                                         "see --dry-run, --click and --export-markers).")
    parser.add_argument("--mode", choices=["beats", "spikes", "drops"], default="beats",
                        help="'beats' cuts on the tempo grid; 'spikes' cuts on the loudest "
                             "acoustic transients for fast-paced edits; 'drops' detects drop "
                             "sections from 20-150 Hz bass loudness and cuts every 4 beats "
                             "outside drops, every half-beat inside them (default: beats).")
    parser.add_argument("--beat-step", type=int, default=1,
                        help="Cut on every Nth beat (default: 1; unused in spikes and drops modes). "
                             "With --subdivide it counts the subdivided points.")
    parser.add_argument("--subdivide", type=int, default=1, metavar="N",
                        help="beats mode: insert N-1 evenly spaced points between each pair of "
                             "consecutive tracked beats (any --beat-tracker), e.g. 2 = 8th notes, "
                             "4 = 16th notes. The new points pass through --min-level-db, "
                             "--min-energy, --min-interval, --beat-step and --beat-offset like "
                             "beats and show in --debug (column 'Sub'). With --cut-on downbeats "
                             "it subdivides the bars. Ignored in spikes/drops modes (default: 1, off).")
    parser.add_argument("--min-interval", type=float, default=None,
                        help="Minimum segment length in seconds, applied exactly as given "
                             "(any value >= 0, including 0). Default: 0.0 in beats/spikes mode; "
                             "in drops mode 0.25 outside drops and 0.12 inside. --auto uses 0 in "
                             "spikes mode and derives it from the beat period in beats mode, unless "
                             "you set it (--min-interval 0 = no spacing).")
    parser.add_argument("--min-level-db", type=float, default=None,
                        help="Drop candidate cuts (drop-start hard cuts included) whose peak "
                             "level (max |sample| within +/-30 ms, dBFS; debug 'Level(dB)') is "
                             f"below this value. Default: {DEFAULT_MIN_LEVEL_DB} in spikes/drops "
                             f"modes ({AUTO_SPIKES_MIN_LEVEL_DB:g} or lower, per song, with --auto in spikes mode); "
                             "off in beats mode, which gates only when it is passed. Passing "
                             "it explicitly makes drops mode check every beat outside drops.")
    parser.add_argument("--min-bass", type=float, default=0.0,
                        help="spikes/drops modes: drop candidates whose normalized 20-150 Hz "
                             "level (debug 'Bass', 0.0-1.0) is below this value; above 0 also makes "
                             "drops mode check every beat outside drops (default: 0.0).")
    parser.add_argument("--snares", action=argparse.BooleanOptionalAction, default=False,
                        help="spikes mode: besides --min-bass kicks, also keep snare-like candidates "
                             "(level >= --snare-min-db, bass within --snare-bass-min..--snare-bass-max).")
    parser.add_argument("--snare-min-db", type=float, default=DEFAULT_SNARE_MIN_DB,
                        help=f"--snares: minimum peak level in dBFS (default: {DEFAULT_SNARE_MIN_DB}).")
    parser.add_argument("--snare-bass-min", type=float, default=DEFAULT_SNARE_BASS_MIN,
                        help=f"--snares: lower normalized bass bound, 0.0-1.0 (default: {DEFAULT_SNARE_BASS_MIN}).")
    parser.add_argument("--snare-bass-max", type=float, default=DEFAULT_SNARE_BASS_MAX,
                        help=f"--snares: upper normalized bass bound, 0.0-1.0 (default: {DEFAULT_SNARE_BASS_MAX}).")
    parser.add_argument("--snare-after-min", type=float, default=DEFAULT_SNARE_AFTER_MIN,
                        help="--snares: also keep one snare per kept kick, the strongest candidate "
                             "this many seconds or more after it (level >= --snare-min-db, bass "
                             f"ignored, bypasses --min-interval) (default: {DEFAULT_SNARE_AFTER_MIN}).")
    parser.add_argument("--snare-after-max", type=float, default=DEFAULT_SNARE_AFTER_MAX,
                        help=f"--snares: end of the timing window after a kept kick, seconds "
                             f"(default: {DEFAULT_SNARE_AFTER_MAX}).")
    parser.add_argument("--double-hit-interval", type=float, default=None,
                        help="spikes mode: keep both of two kicks (candidates passing --min-bass) "
                             "closer than --min-interval when at least this far apart; the second "
                             "is reported as 'double hit' (default: --min-interval, i.e. off).")
    parser.add_argument("--target", choices=["full", "bass"], default="full",
                        help="spikes mode: 'full' takes candidates from full-band percussive "
                             "onsets; 'bass' from onsets of the 20-150 Hz band only, so vocals "
                             "and hi-hats don't create candidates (default: full).")
    parser.add_argument("--beat-offset", type=float, default=0.0,
                        help="Shift interior cut points by this many seconds; negative cuts "
                             "before the beat, e.g. -0.04 (default: 0.0).")
    parser.add_argument("--snap-to-onset", type=float, default=0.0, metavar="MS",
                        help="After beats are tracked, subdivided, filtered and spaced, move each kept "
                             "cut to the strongest onset (drum hit) within +/-MS milliseconds, found "
                             "on the full mix (on the drums stem when stems are separated, e.g. "
                             "--stems). No onset in the window keeps the cut; cuts are never added, "
                             "removed or reordered (of two cuts competing for one onset, the second "
                             "stays on its grid time). --beat-offset is applied after snapping. "
                             "--debug shows the shift (ms) in a 'Snap' column (default: 0, off).")
    parser.add_argument("--gate-source", choices=["mix", "drums"], default="mix",
                        help="Signal each candidate's Level and Onset are measured on: the full mix "
                             "(default) or the Demucs drums stem (separated once and cached in "
                             "--stems-dir), so vocals and synths stop passing the gates. Beats are "
                             "still tracked as before; --snap-to-onset then snaps to drum-stem hits.")
    parser.add_argument("--gate", choices=["absolute", "relative"], default="absolute",
                        help="absolute (default): only --min-level-db/--min-energy gate. relative: "
                             "also drop points whose drum strength (0.25 x normalized onset + 0.75 x "
                             "level mapped from -30..0 dBFS to 0..1, on --gate-source) is below a "
                             "percentile of the song's own strengths, computed separately for beats "
                             "(--gate-main-percentile) and --subdivide points (--gate-percentile), "
                             "and never below half of that group's median; debug reason 'weak', "
                             "column 'Str'.")
    parser.add_argument("--gate-percentile", type=float, default=DEFAULT_GATE_PERCENTILE, metavar="P",
                        help=f"--gate relative: percentile 0-100 of the sub points' strengths a sub "
                             f"point must reach (default: {DEFAULT_GATE_PERCENTILE:g}).")
    parser.add_argument("--gate-main-percentile", type=float, default=DEFAULT_GATE_MAIN_PERCENTILE,
                        metavar="P",
                        help=f"--gate relative: the same for main beats (default: "
                             f"{DEFAULT_GATE_MAIN_PERCENTILE:g}, every beat passes this gate).")
    parser.add_argument("--density", choices=["off", "auto"], default="off",
                        help="beats mode: auto detects sections and their energy; loud/drop sections "
                             "cut on beats + --subdivide 2 points, normal ones on beats, quiet ones "
                             "(intro, breakdown) on beats, or every 2nd beat above 120 BPM. --debug "
                             "prints the section table (default: off).")
    parser.add_argument("--lead-frames", type=int, default=0, metavar="N",
                        help="Place every cut N output frames (at --fps) before its hit, after "
                             "--snap-to-onset and --beat-offset, so the new shot is on screen when "
                             "the hit lands; never onto the start or the previous cut. --debug shows "
                             "the frames applied in a 'Lead' column (default: 0, off).")
    parser.add_argument("--hits", metavar="LIST", default=None,
                        help="Drum-type cuts: classify every onset of the Demucs drums stem as kick, "
                             "snare (claps included) and/or hat, and keep only grid points (beats + "
                             "--subdivide points) with a hit of a chosen type within +/-40 ms "
                             "(+/---snap-to-onset ms when set), then snap them to that hit; "
                             "--beat-offset and --lead-frames apply as usual. LIST: kick, snare, hat, "
                             "all, or a comma list such as kick,snare. --debug adds a 'Hit' column "
                             "(K, S, H, K+S, ...) and per-type counts; --click uses a different pitch "
                             "per type. In spikes mode the candidates are the loud onsets instead of "
                             "grid points. With --auto it replaces the relative gate. 'off' or 'none' "
                             "disables it (default: off; with --auto: kick,snare).")
    parser.add_argument("--detect-808", action=argparse.BooleanOptionalAction, default=False,
                        help="--hits: also count 808 kicks, which Demucs puts in the bass stem, as kicks, "
                             "and drop drums-stem kicks that are only 808 bleed; debug 'K808' and an "
                             "'808' line (default: off in every mode, --auto included).")
    parser.add_argument("--cut-808", action=argparse.BooleanOptionalAction, default=False,
                        help="spikes mode with --hits, experimental: every struck 808 of the bass stem (a new "
                             "attack, not a slide or a swell of the held note) gets its own cut at its own time, "
                             "unless a loud drum hit is already there; a drums-stem kick that is only the 808 still "
                             "ringing (nothing starts in the full mix) gets none. --min-level-db applies to its level in the "
                             "bass stem. --debug lists every 808 candidate with the decision. Replaces "
                             "--detect-808 (default: off, --auto included).")
    parser.add_argument("--intro-beats", action=argparse.BooleanOptionalAction, default=False,
                        help="--cut-808, experimental: when the song's first cut is an 808, also cut on the beat of "
                             "the intro before it: onsets of the full mix with a strong low end, loud enough in "
                             "their own section (--min-level-db below the loudest moment within 1 s) and one of the "
                             "song's usual 808 gaps apart, back to the first gap without one. Never a cut without "
                             "an onset. --debug lists the onsets (default: off, --auto included).")
    parser.add_argument("--match-snares", action=argparse.BooleanOptionalAction, default=False,
                        help="--hits: relabel a hat or untyped hit as snare when its spectrum "
                             "clearly matches the song's own snares/claps better than its hats and kicks "
                             "(debug 'S*'); such a hit may be up to 3 dB quieter than the snares it matches, "
                             "even below --min-level-db (default: off; on with --auto in spikes mode, "
                             "--no-match-snares turns it off).")
    parser.add_argument("--steady-hits", action=argparse.BooleanOptionalAction, default=False,
                        help="--hits kick,snare in spikes mode: where no cut falls for 2.5 s or more, cut on steady "
                             "loud drum hits that are labelled hat or not at all: at least 5, evenly spaced, 0.5 s or "
                             "more apart and clearly louder than the hits around them, up to 5 dB under the level "
                             "limit (debug 'yes (steady)'). Only real hits, never an empty step (default: off; on "
                             "with --auto in spikes mode, --no-steady-hits turns it off).")
    parser.add_argument("--skip-doubles", metavar="KIND[,KIND]", default=None,
                        help="--hits: drop one cut of a double hit. pickup: a kick up to 0.2 s before a snare, with "
                             "no other cut that close (the snare stays). repeat: a kick 0.2-0.32 s after another "
                             "kick, without a snare on it (the first stays). Runs of 3 or more cuts less than 0.2 s "
                             "apart are rolls and never touched. pickup, repeat or pickup,repeat (default: off, "
                             "--auto included).")
    parser.add_argument("--main-beats", action=argparse.BooleanOptionalAction, default=False,
                        help="--auto in spikes mode: cut only on the song's main beats. Of the hits --auto cuts on, "
                             "only those within 70 ms of a tracked beat stay (the loudest one per beat, the grid's "
                             "own constant offset corrected), and whole rolls (4 or more hits up to 0.2 s apart). "
                             "A beat without a cut also takes a quieter hit that is only a snare, down to a limit "
                             "from the song's own snares (-12 dB at the lowest, also below --min-level-db). "
                             "Cuts stay on the real hit; a beat without a hit gets none. When the tracked beats "
                             "don't fit the song, all --auto cuts stay and the reason is printed. --debug shows "
                             "'no (off beat)' (default: off, --auto included).")
    parser.add_argument("--strict-snares", action=argparse.BooleanOptionalAction, default=False,
                        help="--hits, experimental: a hit labelled only snare that is clearly closer to the "
                             "song's hats than to its kick+snare backbeat counts as a hat even in songs whose "
                             "hats vary a lot (default: off, --auto included).")
    parser.add_argument("--hit-strength-percentile", metavar="P|TYPE=P,...", default=None,
                        help="--hits: drop weak hits, below this percentile (0-100) of their type's "
                             "band level in the song; one number for every type or per type, e.g. "
                             "kick=30,snare=10 (default: 0, keep all).")
    parser.add_argument("--drum-classifier", choices=["bands"], default="bands",
                        help="--hits classifier: bands (default) = per-song relative band energy "
                             "(kick 30-150 Hz, snare/clap 150 Hz-2 kHz plus a 2-6 kHz noise burst, "
                             "hat > 6 kHz).")
    parser.add_argument("--min-energy", type=float, default=0.0,
                        help="Drop beats whose onset strength, normalized to the track's peak "
                             "(0.0-1.0), is below this value so quiet passages hold the "
                             "current clip (default: 0.0, keep all beats).")
    parser.add_argument("--debug", action=argparse.BooleanOptionalAction, default=False,
                        help="Print one row per candidate cut: time, gap, level, onset, bass, kept.")
    parser.add_argument("--dry-run", action=argparse.BooleanOptionalAction, default=False,
                        help="Analyze only: print the debug table and cut times, render nothing.")
    parser.add_argument("--preview", action=argparse.BooleanOptionalAction, default=False,
                        help="Fast low-quality render: 480p short side, x264 ultrafast preset.")
    parser.add_argument("--start-bpm", type=float, default=None,
                        help="Initial tempo estimate for the beat tracker (default: librosa's 120).")
    parser.add_argument("--resolution", choices=SUPPORTED_RESOLUTIONS, default="1920x1080",
                        help="Output resolution (default: 1920x1080).")
    parser.add_argument("--fps", type=int, default=30, help="Output frame rate (default: 30).")
    parser.add_argument("--shuffle", action=argparse.BooleanOptionalAction, default=False,
                        help="Shuffle the clip playlist order (each clip still plays sequentially).")
    parser.add_argument("--seed", type=int, default=None,
                        help="Random seed for a reproducible shuffled playlist (implies --shuffle).")
    parser.add_argument("--restart-clips", action=argparse.BooleanOptionalAction, default=False,
                        help="Previous clip behavior: strict round-robin, a clip whose rest is too "
                             "short restarts from 0. Default: continuity, i.e. each clip continues "
                             "where it stopped and clips with too little left are skipped until "
                             "every clip is used up, then all start from 0 again.")
    parser.add_argument("--min-clip-remain", type=float, default=DEFAULT_MIN_CLIP_REMAIN,
                        help="Continuity: skip a clip when less than this many seconds of it are "
                             f"left, even if the segment would fit (default: {DEFAULT_MIN_CLIP_REMAIN}; "
                             "unused with --restart-clips).")
    parser.add_argument("--cache", action=argparse.BooleanOptionalAction, default=True,
                        help="Transcode each clip once to a proxy at the output size/fps "
                             "(480p with --preview) and render from it; proxies are reused while "
                             "the source's size and mtime are unchanged. --no-cache renders "
                             "straight from the sources (default: on).")
    parser.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR,
                        help=f"Proxy cache folder (default: {DEFAULT_CACHE_DIR}).")
    parser.add_argument("--click", metavar="FILE.wav",
                        help="Write the song with a short click at every cut time (WAV, song at "
                             "-6 dB). Without --clips-dir/--output nothing is rendered.")
    ai = parser.add_argument_group(
        "AI analysis (optional: .venv/bin/pip install -r requirements-ai.txt)")
    ai.add_argument("--stems", action=argparse.BooleanOptionalAction, default=False,
                    help="Separate the song into drums/bass/other/vocals stems with Demucs "
                         "(htdemucs, CPU), cached in --stems-dir by the file's SHA-256.")
    ai.add_argument("--stems-dir", default=DEFAULT_STEMS_DIR,
                    help=f"Stem cache folder (default: {DEFAULT_STEMS_DIR}).")
    ai.add_argument("--analyze-on", choices=["mix", "drums", "bass", "vocals"], default="mix",
                    help="Signal to analyze: the full mix (default) or a stem (implies --stems). "
                         "Onsets, beats, levels and bass all come from it, so level gates are "
                         "relative to the stem; e.g. --mode spikes --analyze-on drums catches "
                         "kicks that have little bass in the mix.")
    ai.add_argument("--beat-tracker", choices=["librosa", "beatthis", "madmom"], default="librosa",
                    help="Beat tracker for beats/drops modes and downbeats: librosa (default; "
                         "downbeats estimated every 4 beats), beatthis (Beat This! neural "
                         "beats + downbeats) or madmom (RNN + DBN).")
    ai.add_argument("--sections", action=argparse.BooleanOptionalAction, default=False,
                    help="Detect song sections (intro/verse/chorus/drop/outro), print them and "
                         "export them as section markers with --export-markers.")
    ai.add_argument("--section-method", choices=["auto", "allin1", "librosa"], default="auto",
                    help="auto (default): allin1 when installed, else a librosa novelty/energy "
                         "fallback; allin1 or librosa force one.")
    ai.add_argument("--avoid-vocals", nargs="?", const="shift", default="off",
                    choices=["off", "shift", "strict"],
                    help="Vocal-aware cuts on the vocals stem (implies --stems): cuts landing on "
                         "singing move to the nearest word gap within --vocal-shift-max; "
                         "'--avoid-vocals strict' drops them when no gap is reachable "
                         "(default: off; bare --avoid-vocals = shift).")
    ai.add_argument("--vocal-shift-max", type=float, default=0.08,
                    help="--avoid-vocals: farthest a cut may move, seconds (default: 0.08).")
    parser.add_argument("--auto", action=argparse.BooleanOptionalAction, default=False,
                        help="Cut on every real kick/snare hit: --mode spikes --analyze-on drums --hits "
                             f"kick,snare --min-interval 0 --min-level-db {AUTO_SPIKES_MIN_LEVEL_DB:g} "
                             "(lower, down to -12, when the song's own kicks and snares are quieter) "
                             "--snap-to-onset 40 --lead-frames 2 --match-snares --steady-hits; no beat grid, no spacing. With --mode "
                             "beats it cuts on the beat grid instead: --beat-tracker beatthis, "
                             "--gate-source drums, --density auto, --hits kick,snare --subdivide 4, snap "
                             "40, lead 2, and --start-bpm (with a half/double tempo check), "
                             "--min-interval and --beat-step from the song and --style. Without --mode, "
                             "an option that only works on the grid (--style, --subdivide 2+, "
                             "--beat-step 2+, --density auto, --cut-on downbeats) also selects beats "
                             "mode. Prints a table of the values and why. Options you pass, or that a "
                             "preset sets, are never changed.")
    parser.add_argument("--style", choices=["fast", "medium", "smooth"], default="medium",
                        help="--auto on the beat grid (selects --mode beats unless you set the mode): "
                             "cut density, fast (dense), medium (every beat), smooth (every 2nd beat, "
                             "longer shots) (default: medium).")
    ai.add_argument("--cut-on", choices=["beats", "downbeats"], default="beats",
                    help="beats mode: cut on every beat (default) or on downbeats only "
                         "(--beat-step then counts bars).")
    parser.add_argument("--export-markers", metavar="DIR",
                        help="Write the cut times (and drop sections in drops mode) for editors: "
                             "markers.csv, markers.edl (CMX3600, Resolve marker import), "
                             "timeline.fcpxml (FCPXML 1.9), markers.json + import_markers.jsx "
                             "(After Effects). Timecodes use --fps. Works with --dry-run; without "
                             "--clips-dir/--output nothing is rendered.")
    parser.add_argument("--marker-paths", choices=["absolute", "relative"], default="absolute",
                        help="Media path in the exported timeline.fcpxml: absolute file:// URI (default; "
                             "Resolve/Final Cut find the song without relinking) or relative to the "
                             "export folder (keeps working when both folders move together).")
    parser.add_argument("--timecode-start", default="00:00:00:00", metavar="HH:MM:SS:FF",
                        help="Timecode of the song's first frame in exported markers, e.g. "
                             "01:00:00:00 to match a default Resolve timeline (default: 00:00:00:00).")
    return parser


def _preset_actions(parser: argparse.ArgumentParser) -> dict[str, argparse.Action]:
    return {a.dest: a for a in parser._actions if a.dest not in PRESET_META_KEYS}


def _is_bool_action(action: argparse.Action) -> bool:
    return isinstance(action, argparse.BooleanOptionalAction)


def load_preset(path: str, parser: argparse.ArgumentParser) -> dict:
    """Read a YAML preset and return ``{dest: value}`` converted like CLI values.

    Keys may be written as flag names (``start-bpm``, ``--start-bpm``) or dest
    names (``start_bpm``). Unknown keys, wrong types and invalid choices are
    reported through ``parser.error``.
    """
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        parser.error(f"--preset: file not found: {path}")
    except yaml.YAMLError as exc:
        parser.error(f"--preset {path}: invalid YAML: {exc}")
    if data is None:
        return {}
    if not isinstance(data, dict):
        parser.error(f"--preset {path}: expected a mapping of option: value")

    actions = _preset_actions(parser)
    values: dict = {}
    for raw_key, value in data.items():
        dest = str(raw_key).strip().lstrip("-").replace("-", "_")
        action = actions.get(dest)
        if action is None:
            parser.error(f"--preset {path}: unknown option {raw_key!r}")
        flag = action.option_strings[0]
        if _is_bool_action(action):
            if not isinstance(value, bool):
                parser.error(f"--preset {path}: {flag} must be true or false, got {value!r}")
        elif value is not None:
            if isinstance(value, (bool, list, dict)):
                parser.error(f"--preset {path}: invalid value for {flag}: {value!r}")
            if action.type is int and isinstance(value, float) and not value.is_integer():
                parser.error(f"--preset {path}: {flag} must be an integer, got {value!r}")
            convert = action.type or str
            try:
                value = convert(value) if not isinstance(value, str) else convert(value.strip())
            except (TypeError, ValueError):
                parser.error(f"--preset {path}: invalid value for {flag}: {value!r}")
            if action.choices is not None and value not in action.choices:
                parser.error(f"--preset {path}: {flag} must be one of "
                             f"{', '.join(map(str, action.choices))}, got {value!r}")
        values[dest] = value
    return values


def preset_values(args: argparse.Namespace, parser: argparse.ArgumentParser) -> dict:
    """Options written by ``--save-preset``: tuning options in flag order, ``None`` left out.

    With ``--auto`` only the options that were chosen (command line, preset or
    ``AUTO_DEFAULTS``) and the mode are written: a parser default saved next to
    ``auto: true`` would count as the user's choice and switch --auto off for it.
    """
    out = {}
    chosen = set(getattr(args, "user_set", ())) | {"auto", "mode"} if getattr(args, "auto", False) else None
    for dest, action in _preset_actions(parser).items():
        if dest in PRESET_RUN_KEYS or (chosen is not None and dest not in chosen):
            continue
        value = getattr(args, dest, None)
        if value is not None:
            out[action.option_strings[0].lstrip("-")] = value
    return out


def save_preset(path: str, args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(preset_values(args, parser), sort_keys=False), encoding="utf-8")


def explicit_dests(argv: list[str]) -> set[str]:
    """Dest names of options given on the command line (defaults suppressed)."""
    probe = build_parser()
    for action in probe._actions:
        action.default = argparse.SUPPRESS
        action.required = False
    ns, _ = probe.parse_known_args(argv)
    return set(vars(ns))


def auto_mode(args: argparse.Namespace) -> str:
    """The mode ``--auto`` uses: the user's, else ``spikes``.

    An option the user set that only works on the beat grid selects ``beats``,
    so it is never silently ignored.
    """
    if "mode" in args.user_set:
        return args.mode
    grid = {"style": True, "subdivide": args.subdivide > 1, "beat_step": args.beat_step > 1,
            "density": args.density == "auto", "cut_on": args.cut_on == "downbeats"}
    return "beats" if any(needs and dest in args.user_set for dest, needs in grid.items()) else "spikes"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    if argv is None:
        argv = sys.argv[1:]
    parser = build_parser()
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--preset")
    known, _ = pre.parse_known_args(argv)
    preset = {}
    if known.preset:
        # Preset values become parser defaults, so any flag given explicitly wins.
        preset = load_preset(known.preset, parser)
        parser.set_defaults(**preset)
    args = parser.parse_args(argv)
    # Options the user chose (command line or preset): --auto never changes them.
    args.user_set = frozenset(explicit_dests(argv)) | frozenset(preset)
    if args.auto:
        args.mode = auto_mode(args)

    if not args.audio:
        if args.save_preset:
            args.save_only = True
            return args
        parser.error("the following arguments are required: --audio")
    args.save_only = False

    args.analysis_only = args.dry_run or (
        bool(args.click or args.export_markers) and not args.clips_dir and not args.output)
    if not args.analysis_only:
        missing = [f for f, v in (("--clips-dir", args.clips_dir), ("--output", args.output)) if not v]
        if missing:
            parser.error(f"the following arguments are required: {', '.join(missing)}")
    if args.beat_step < 1:
        parser.error("--beat-step must be >= 1")
    if args.subdivide < 1:
        parser.error("--subdivide must be >= 1")
    for flag, pct in (("--gate-percentile", args.gate_percentile),
                      ("--gate-main-percentile", args.gate_main_percentile)):
        if not (math.isfinite(pct) and 0.0 <= pct <= 100.0):
            parser.error(f"{flag} must be between 0 and 100")
    if args.lead_frames < 0:
        parser.error("--lead-frames must be >= 0")
    if args.auto:
        # --auto defaults: kick/snare hits, off the grid (spikes). Options the user set win.
        defaults = {**AUTO_DEFAULTS, **(AUTO_GRID_DEFAULTS if args.mode != "spikes" else {})}
        for dest, value in defaults.items():
            if dest not in args.user_set:
                setattr(args, dest, value)
                args.user_set |= {dest}
    from src.drum_hits import parse_hit_types, parse_strength_percentiles

    try:
        off = args.hits is None or str(args.hits).strip().lower() in HITS_OFF
        args.hit_types = None if off else parse_hit_types(args.hits)
        args.hit_percentiles = parse_strength_percentiles(args.hit_strength_percentile)
    except ValueError as exc:
        parser.error(f"--hits: {exc}" if "--hit-strength" not in str(exc) else str(exc))
    from src.drum_hits import parse_doubles

    try:
        args.skip_doubles = ",".join(parse_doubles(args.skip_doubles)) or None
    except ValueError as exc:
        parser.error(f"--skip-doubles: {exc}")
    if not (math.isfinite(args.snap_to_onset) and args.snap_to_onset >= 0):
        parser.error("--snap-to-onset must be a number of milliseconds >= 0")
    if args.min_interval is not None and args.min_interval < 0:
        parser.error("--min-interval must be >= 0")
    if not 0.0 <= args.min_energy <= 1.0:
        parser.error("--min-energy must be between 0.0 and 1.0")
    if args.start_bpm is not None and args.start_bpm <= 0:
        parser.error("--start-bpm must be > 0")
    if not 0.0 <= args.min_bass <= 1.0:
        parser.error("--min-bass must be between 0.0 and 1.0")
    if not math.isfinite(args.snare_min_db):
        parser.error("--snare-min-db must be a finite number")
    if not (0.0 <= args.snare_bass_min <= 1.0 and 0.0 <= args.snare_bass_max <= 1.0):
        parser.error("--snare-bass-min and --snare-bass-max must be between 0.0 and 1.0")
    if args.snare_bass_min > args.snare_bass_max:
        parser.error("--snare-bass-min must be <= --snare-bass-max")
    if not (math.isfinite(args.snare_after_min) and math.isfinite(args.snare_after_max)
            and args.snare_after_min >= 0):
        parser.error("--snare-after-min and --snare-after-max must be finite and >= 0")
    if args.snare_after_min > args.snare_after_max:
        parser.error("--snare-after-min must be <= --snare-after-max")
    if args.double_hit_interval is not None and not (
            math.isfinite(args.double_hit_interval) and args.double_hit_interval >= 0):
        parser.error("--double-hit-interval must be >= 0")
    if args.min_level_db is not None and not math.isfinite(args.min_level_db):
        parser.error("--min-level-db must be a finite number")
    if not (math.isfinite(args.vocal_shift_max) and args.vocal_shift_max >= 0):
        parser.error("--vocal-shift-max must be a finite number >= 0")
    if not (math.isfinite(args.min_clip_remain) and args.min_clip_remain >= 0):
        parser.error("--min-clip-remain must be a finite number >= 0")
    if args.fps <= 0:
        parser.error("--fps must be > 0")
    try:
        parse_timecode(args.timecode_start, args.fps)
    except ValueError as exc:
        parser.error(f"--timecode-start: {exc}")
    return args


def format_debug_table(rows: list[dict]) -> str:
    """Render analyze_beats debug rows as a fixed-width text table.

    ``Bar`` shows ``1`` for candidates on a downbeat (first beat of a bar).
    With ``--subdivide`` rows carry ``sub`` and a ``Sub`` column shows ``+k``
    for the k-th inserted point after a tracked beat (blank on the beat).
    With ``--snap-to-onset`` a ``Snap`` column (milliseconds) shows each kept cut's shift
    (blank for dropped candidates); ``Time`` is the final, snapped cut time.
    ``--gate relative`` adds ``Str`` (drum strength) and ``--lead-frames`` adds ``Lead``
    (frames applied); ``Time`` is then the final time after the lead.
    """
    subdivide = any("sub" in r for r in rows)
    snap = any("snap_ms" in r for r in rows)
    strength = any("strength" in r for r in rows)
    lead = any("lead" in r for r in rows)
    hit = any("hit" in r for r in rows)
    sub_head = f" | {'Sub':>3}" if subdivide else ""
    snap_head = f" | {'Snap':>7}" if snap else ""
    str_head = f" | {'Str':>5}" if strength else ""
    lead_head = f" | {'Lead':>4}" if lead else ""
    hit_head = f" | {'Hit':<5}" if hit else ""
    header = (f"{'Time':>9} | {'Gap':>7} | {'Level(dB)':>9} | {'Onset':>6} | {'Bass':>6} | {'Bar':>3}"
              f"{sub_head}{snap_head}{str_head}{lead_head}{hit_head} | Kept")
    lines = [header, "-" * len(header)]
    for r in rows:
        if r["kept"]:
            kept = f"yes ({r['reason']})" if r["reason"] else "yes"
        else:
            kept = f"no ({r['reason']})"
        bar = "1" if r.get("downbeat") else ""
        sub = (f" | {('+' + str(r['sub'])) if r.get('sub') else '':>3}") if subdivide else ""
        if snap:
            ms = r.get("snap_ms")
            sub += f" | {'' if ms is None else f'{ms:+.1f}':>7}"
        if strength:
            st = r.get("strength")
            sub += f" | {'' if st is None else f'{st:.3f}':>5}"
        if lead:
            ld = r.get("lead")
            sub += f" | {'' if not ld else f'-{ld}':>4}"
        if hit:
            sub += f" | {r.get('hit') or '':<5}"
        lines.append(
            f"{r['time']:9.3f} | {r['gap']:7.3f} | {r['level_db']:9.2f} | "
            f"{r['onset']:6.3f} | {r['bass']:6.3f} | {bar:>3}{sub} | {kept}"
        )
    return "\n".join(lines)


def analyzer_kwargs(args: argparse.Namespace) -> dict:
    """Keyword arguments for ``analyze_beats`` from parsed CLI options."""
    return dict(
        beat_step=args.beat_step,
        min_interval=args.min_interval,
        beat_offset=args.beat_offset,
        min_energy=args.min_energy,
        start_bpm=args.start_bpm,
        mode=args.mode,
        min_level_db=args.min_level_db,
        debug=args.debug or args.dry_run or bool(args.export_markers),
        target=args.target,
        min_bass=args.min_bass,
        snares=args.snares,
        snare_min_db=args.snare_min_db,
        snare_bass_min=args.snare_bass_min,
        snare_bass_max=args.snare_bass_max,
        double_hit_interval=args.double_hit_interval,
        snare_after_min=args.snare_after_min,
        snare_after_max=args.snare_after_max,
        cut_on=args.cut_on,
        subdivide=args.subdivide,
        snap_to_onset=args.snap_to_onset,
        gate=args.gate,
        gate_percentile=args.gate_percentile,
        gate_main_percentile=args.gate_main_percentile,
        lead_frames=args.lead_frames,
        fps=args.fps,
    )


def needs_stems(args: argparse.Namespace) -> bool:
    return bool(args.stems or args.analyze_on != "mix" or args.avoid_vocals != "off"
                or args.gate_source == "drums" or getattr(args, "hit_types", None))


def run_analysis(args: argparse.Namespace, log=print) -> dict:
    """Full analysis pipeline for parsed options: stems, beat tracker, ``analyze_beats``.

    Returns the ``analyze_beats`` result, plus ``stems`` (``{name: path}``)
    when stems were separated. Raises ``MissingDependencyError`` (a
    ``RuntimeError``) when an AI flag is used without its optional package.
    """
    fixed = []
    if args.auto:
        from src.auto_settings import adaptive_choices

        user_set = getattr(args, "user_set", frozenset())
        fixed = adaptive_choices(user_set, {d: getattr(args, d) for d in user_set if hasattr(args, d)},
                                 hits=bool(getattr(args, "hit_types", None)), mode=args.mode)
        args = argparse.Namespace(**{**vars(args), **{c.dest: c.value for c in fixed if not c.overridden}})
    stems = None
    if needs_stems(args):
        from src.ai import stems as stems_mod

        log(f"Separating stems (htdemucs, cached in {args.stems_dir}) ...")
        stems = {k: str(v) for k, v in stems_mod.separate(args.audio, args.stems_dir).items()}
    analysis_audio = stems[args.analyze_on] if stems and args.analyze_on != "mix" else None

    beats = None
    tracker = args.beat_tracker
    if tracker != "librosa":
        from src.ai import beat_tracking

        # Neural trackers listen to the mix (or the chosen stem, like the analyzer).
        beats = beat_tracking.track(analysis_audio or args.audio, tracker)

    # The drum hits come before --auto: its level limit is measured on the song's own kicks and snares.
    cut_808 = args.cut_808 and args.mode == "spikes" and "kick" in (args.hit_types or [])
    hits = None
    if args.hit_types:
        import librosa

        from src.drum_hits import classify

        y_dr, sr_dr = librosa.load(stems["drums"], sr=None, mono=True)
        # --detect-808: 808 kicks live in the bass stem (src.drum_hits.add_808).
        if args.cut_808 and not cut_808:
            log("Note: --cut-808 only applies in spikes mode with kick hits; ignored.")
        if args.intro_beats and not cut_808:
            log("Note: --intro-beats needs --cut-808 in spikes mode; ignored.")
        use_808 = args.detect_808 and not cut_808 and stems.get("bass")
        y_bass = librosa.load(stems["bass"], sr=sr_dr, mono=True)[0] if use_808 else None
        match = {"snares_by_match": True} if args.match_snares else {}
        if args.strict_snares:
            match["strict_snares"] = True
        hits = classify(y_dr, sr_dr, y_bass, **match)

    auto = None
    if args.auto:
        from src.auto_settings import choose, format_table

        user_set = getattr(args, "user_set", frozenset())
        auto = choose(args.audio, args.style, user_set=user_set,
                      user_values={d: getattr(args, d) for d in user_set if hasattr(args, d)}, beats=beats,
                      analysis_audio=analysis_audio,
                      adaptive={"gate": args.gate, "density": args.density, "mode": args.mode,
                                "hits": bool(getattr(args, "hit_types", None))},
                      drum_hits=hits if args.analyze_on == args.gate_source == "drums" else None)
        auto.choices[:0] = fixed
        log(format_table(auto))
        args = argparse.Namespace(**{**vars(args), **auto.values()})
    if args.subdivide > 1 and args.mode != "beats":
        log(f"Note: --subdivide {args.subdivide} only applies in beats mode; ignored in {args.mode} mode.")
    kwargs = analyzer_kwargs(args)
    if analysis_audio:
        kwargs["analysis_audio"] = analysis_audio
    if beats is not None:
        kwargs["beats"] = beats
    if stems and args.snap_to_onset > 0:
        kwargs["snap_audio"] = stems["drums"]
    if args.gate_source == "drums":
        kwargs.update(gate_audio=stems["drums"], gate_source="drums")
    main_beats = args.main_beats and args.auto and args.mode == "spikes" and hits is not None and beats is not None
    if main_beats:
        kwargs["main_beats"] = True
    elif args.main_beats:
        log("Note: --main-beats needs --auto in spikes mode with --hits and a neural beat tracker; ignored.")
    if args.skip_doubles and hits is None:
        log("Note: --skip-doubles needs --hits; ignored.")
    ringing_808 = None
    if hits is not None:
        kwargs.update(drum_hits=hits, hit_types=args.hit_types, hit_percentiles=args.hit_percentiles,
                      hit_window_ms=args.snap_to_onset if args.snap_to_onset > 0 else 40.0)
        if args.steady_hits:
            kwargs["steady_hits"] = True
        if args.skip_doubles:
            kwargs["skip_doubles"] = args.skip_doubles.split(",")
        if cut_808:
            from src.drum_hits import attacks_808, drop_ringing_808, low_onsets

            level_gate = DEFAULT_MIN_LEVEL_DB if args.min_level_db is None else args.min_level_db
            y_bass = librosa.load(stems["bass"], sr=sr_dr, mono=True)[0]
            y_mix = librosa.load(args.audio, sr=sr_dr, mono=True)[0]
            kwargs["attacks_808"] = attacks_808(y_bass, sr_dr)
            kwargs["drum_hits"], ringing_808 = drop_ringing_808(kwargs["drum_hits"], kwargs["attacks_808"],
                                                                y_mix, y_bass, sr_dr, level_gate)
            if args.intro_beats:
                first = min((a["time"] for a in kwargs["attacks_808"]
                             if a["decision"] == "808" and a["level_db"] >= level_gate), default=0.0)
                kwargs["intro_onsets"] = low_onsets(y_mix, sr_dr, first)
    density_method = None
    if args.density == "auto":
        if args.mode == "beats":
            from src.adaptive import density_sections

            plan, density_method = density_sections(
                args.audio, args.section_method, beats=(beats or {}).get("beats") or None,
                downbeats=(beats or {}).get("downbeats") or None)
            kwargs["density"] = plan
        else:
            log(f"Note: --density auto only applies in beats mode; ignored in {args.mode} mode.")
    analysis = analyze_beats(args.audio, **kwargs)
    if main_beats:
        log(main_beats_line(analysis["main_beats"]))
    if ringing_808:
        analysis["ringing_808"] = ringing_808
    if density_method:
        analysis["density_method"] = density_method
    if stems:
        analysis["stems"] = stems
    if auto is not None:
        analysis["auto"] = auto
    if args.avoid_vocals != "off":
        from src.vocal_cuts import apply_to_analysis

        apply_to_analysis(analysis, stems["vocals"], args.avoid_vocals, args.vocal_shift_max,
                          args.min_interval)
    if args.sections:
        from src.sections import detect_sections

        known_beats = analysis.get("beats") or (beats or {}).get("beats")
        sections, method = detect_sections(
            args.audio, args.section_method, beats=known_beats or None,
            downbeats=analysis.get("downbeats") or None)
        analysis["sections"], analysis["section_method"] = sections, method
    return analysis


def main_beats_line(fit: dict) -> str:
    """What --main-beats did, or why it did nothing."""
    if fit["misfit"]:
        return f"Main beats: the beat grid doesn't fit this song: {fit['misfit']}. All {fit['before']} --auto cuts stay."
    return (f"Main beats: {fit['cuts']} of {fit['before']} cuts are on a beat"
            + (f" or in a roll ({fit['rolls']} roll hits)" if fit["rolls"] else "")
            + (f"; {fit['quiet_snares']} quiet snares on a beat added (limit {fit['snare_limit']:g} dB)"
               if fit["quiet_snares"] else "")
            + f"; the tracked beats are {abs(fit['offset']) * 1000:.0f} ms "
            f"{'late' if fit['offset'] < 0 else 'early'}, corrected")


def adaptive_summary(analysis: dict) -> list[str]:
    """--debug lines for the opt-in adaptive features (nothing when none is on)."""
    lines = []
    if analysis.get("gate_source"):
        lines.append(f"Gate source: {analysis['gate_source']} (Level and Onset measured on the "
                     f"{analysis['gate_source']} stem)")
    gate = analysis.get("gate")
    if gate:
        parts = [f"{g} P{v['percentile']:g}: strength >= {v['threshold']:.3f} ({v['kept']}/{v['count']} kept)"
                 for g, v in gate["groups"].items()]
        lines.append("Gate: relative, per group: " + ("; ".join(parts) if parts else "no candidates"))
    if analysis.get("density"):
        from src.adaptive import format_section_table

        lines.append(format_section_table(analysis["density"], analysis.get("density_method", "")))
    hits = analysis.get("hits")
    if hits:
        from src.drum_hits import LETTER

        on = hits["onsets"]
        pct = ", ".join(f"{k} P{v:g}" for k, v in hits["percentiles"].items() if v)
        lines.append("Hits (bands, drums stem): "
                     f"onsets K {on['kick']}, S {on['snare']}, H {on['hat']}, untyped {on['untyped']}; "
                     f"chosen {'+'.join(LETTER[k] for k in hits['types'])} within +/-{hits['window_ms']:g} ms"
                     + (f" ({pct})" if pct else "") + f": {hits['chosen_onsets']} hits; cuts "
                     + ", ".join(f"{LETTER[k]} {n}" for k, n in hits["cuts"].items()))
        if "matched" in hits:  # only with --match-snares, when it relabelled something
            m = hits["matched"]
            lines.append(f"Matched snares: {m['onsets']} hat/untyped hits relabelled S*; cuts on them {m['cuts']}")
        for s in analysis.get("steady_hits", []):
            lines.append(f"Steady hits (no kick/snare around): {len(s)} from {s[0]:.3f} to {s[-1]:.3f}, "
                         f"every {(s[-1] - s[0]) / (len(s) - 1):.3f} s")
        if "k808" in hits:  # only when the bass stem changed something
            k = hits["k808"]
            lines.append(f"808 (bass stem): {k['onsets']} kick onsets marked 808 ({k['added']} new), "
                         f"{k['bleed']} drums-stem kicks dropped as 808 bleed; cuts on 808 kicks {k['cuts']}")
    if "attacks_808" in analysis:
        rows = analysis["attacks_808"]
        lines.append(f"808 candidates (bass stem): {len(rows)}, struck "
                     f"{sum(a['decision'].startswith('808') for a in rows)}")
        lines.append(f"{'Attack':>9} | {'Level(dB)':>9} | {'Click(dB)':>9} | {'Low(dB)':>7} | Decision")
        lines += [f"{a['time']:9.3f} | {a['level_db']:9.2f} | {a['click_db']:9.1f} | {a['low_db']:7.1f} | {a['decision']}"
                  for a in rows]
    if analysis.get("ringing_808"):
        rows = analysis["ringing_808"]
        lines.append(f"Drums-stem kicks that are only a ringing 808 (nothing starts in the full mix): {len(rows)}")
        lines += [f"{r['time']:9.3f} | {r['label']:<5} | {r['since_808']:.3f} s after the 808 | mix rise "
                  f"{r['rise_db']:.1f} dB, mean {r['mean_rise_db']:.1f} dB" for r in rows]
    if "intro_beats" in analysis:
        rows = analysis["intro_beats"]
        lines.append(f"Intro beats (low end of the full mix, before the first 808): {len(rows)} onsets, "
                     f"{sum(r['decision'] == 'beat' for r in rows)} beats")
        lines += [f"{r['time']:9.3f} | low rise {r['low_rise_db']:5.1f} dB | level in section {r['level_db']:6.2f} dB"
                  f" | {r['decision']}" for r in rows]
    if analysis.get("lead_frames"):
        lines.append(f"Lead: cuts placed {analysis['lead_frames']} frame(s) at {analysis['fps']:g} fps "
                     f"before the hit (Time is final)")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.save_preset:
        save_preset(args.save_preset, args, build_parser())
        print(f"Saved preset {args.save_preset}")
        if args.save_only:
            return 0
    try:
        analysis = run_analysis(args)
        if args.debug or args.dry_run:
            print(format_debug_table(analysis.get("debug", [])))
            for line in adaptive_summary(analysis):
                print(line)
        print(
            f"BPM: {analysis['bpm']:.2f} | duration: {analysis['duration']:.2f}s | "
            f"segments: {analysis['clip_count']}"
        )
        if analysis.get("downbeats") and (args.debug or args.dry_run):
            tracker = analysis.get("beat_tracker", "librosa")
            print(f"Downbeats ({len(analysis['downbeats'])}, {tracker}): "
                  + ", ".join(f"{t:.3f}" for t in analysis["downbeats"]))
        if "vocal_cuts" in analysis:
            acts = [r["action"] for r in analysis["vocal_cuts"]]
            print(f"Vocals ({args.avoid_vocals}, active {analysis['vocal_activity_ratio']:.0%} of the song): "
                  f"{acts.count('shifted')} cuts shifted to gaps, {acts.count('kept')} kept on vocals, "
                  f"{acts.count('dropped')} dropped, {acts.count('clear')} clear")
        if analysis.get("sections"):
            print(f"Sections ({analysis['section_method']}): " + ", ".join(
                f"{s['start']:.2f}-{s['end']:.2f} {s['label']}" for s in analysis["sections"]))
        interior = analysis["cut_points"][1:-1]
        if args.click:
            extra = {"kinds": analysis["cut_hits"]} if analysis.get("hits") else {}
            print(f"Wrote click track {write_click_track(args.audio, interior, args.click, **extra)}")
        if args.export_markers:
            paths = export_markers(analysis, args.export_markers, fps=args.fps, audio_path=args.audio,
                                   resolution=args.resolution, timecode_start=args.timecode_start,
                                   media_paths=args.marker_paths)
            print(f"Wrote markers to {args.export_markers}: " + ", ".join(p.name for p in paths.values()))
        if args.analysis_only:
            print(f"Cuts ({len(interior)}): " + ", ".join(f"{t:.3f}" for t in interior))
            return 0
        output = build_video(
            analysis["cut_points"],
            clips_dir=args.clips_dir,
            audio_path=args.audio,
            output_path=args.output,
            resolution=args.resolution,
            fps=args.fps,
            shuffle=args.shuffle,
            seed=args.seed,
            preview=args.preview,
            cache_dir=args.cache_dir if args.cache else None,
            restart_clips=args.restart_clips,
            min_clip_remain=args.min_clip_remain,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {output}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
