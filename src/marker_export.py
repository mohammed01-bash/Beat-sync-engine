"""Export cuts, downbeats, drops and sections as editor markers: CSV, EDL, FCPXML, JSON + AE script."""

from __future__ import annotations

import csv
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

import soundfile as sf

CSV_NAME = "markers.csv"
EDL_NAME = "markers.edl"
FCPXML_NAME = "timeline.fcpxml"
JSON_NAME = "markers.json"
JSX_NAME = "import_markers.jsx"

CUT_COLOR = "ResolveColorBlue"
DROP_COLOR = "ResolveColorRed"
DOWNBEAT_COLOR = "ResolveColorGreen"
SECTION_COLOR = "ResolveColorYellow"
EDL_COLORS = {"cut": CUT_COLOR, "drop": DROP_COLOR, "downbeat": DOWNBEAT_COLOR, "section": SECTION_COLOR}
SPAN_TYPES = ("drop", "section")  # markers with a duration
TYPE_ORDER = {"cut": 0, "downbeat": 1, "section": 2, "drop": 3}
FCPXML_VERSION = "1.9"
MEDIA_PATHS = ("absolute", "relative")

_TC_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[:;](\d{2})$")


def frames_to_timecode(frames: int, fps: int) -> str:
    """Non-drop-frame ``HH:MM:SS:FF`` for a whole frame count at integer ``fps``."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    if frames < 0:
        raise ValueError("frames must be >= 0")
    ff = frames % fps
    total_seconds = frames // fps
    return f"{total_seconds // 3600:02d}:{total_seconds // 60 % 60:02d}:{total_seconds % 60:02d}:{ff:02d}"


def parse_timecode(tc: str, fps: int) -> int:
    """``HH:MM:SS:FF`` (non-drop) to a frame count; raises ``ValueError`` when invalid."""
    match = _TC_RE.match(tc.strip())
    if not match:
        raise ValueError(f"invalid timecode {tc!r}; expected HH:MM:SS:FF")
    hh, mm, ss, ff = (int(g) for g in match.groups())
    if mm >= 60 or ss >= 60 or ff >= fps:
        raise ValueError(f"invalid timecode {tc!r} at {fps} fps")
    return ((hh * 60 + mm) * 60 + ss) * fps + ff


def seconds_to_frames(t: float, fps: int) -> int:
    """Nearest frame, same quantization as the renderer (``round(t * fps)``)."""
    return int(round(float(t) * fps))


def collect_markers(analysis: dict) -> list[dict]:
    """Markers from an ``analyze_beats`` result (plus optional ``sections``).

    Types: ``cut`` (interior cut points), ``downbeat`` (``analysis["downbeats"]``),
    ``drop`` (``analysis["drops"]`` spans) and ``section`` (``analysis["sections"]``
    dicts with ``start``/``end``/``label``). Each marker has ``type``, ``time``,
    ``duration`` (seconds, ``0`` for point markers), ``label``, ``level_db``
    and ``bass`` (from kept debug rows for cuts, else ``None``) and ``name``.
    Sorted by time; on ties cuts first, then downbeats, sections, drops.
    """
    rows = {}
    for row in analysis.get("debug") or []:
        if row.get("kept"):
            rows[round(float(row["time"]), 6)] = row
    markers = []

    def add(kind, t, duration=0.0, label="", level=None, bass=None):
        markers.append({"type": kind, "time": float(t), "duration": float(duration), "label": label,
                        "level_db": level, "bass": bass})

    for t in analysis["cut_points"][1:-1]:
        row = rows.get(round(float(t), 6))
        add("cut", t, level=None if row is None else float(row["level_db"]),
            bass=None if row is None else float(row["bass"]))
    for t in analysis.get("downbeats") or []:
        if 0.0 <= float(t) < float(analysis["duration"]):
            add("downbeat", t)
    for start, end in analysis.get("drops") or []:
        add("drop", start, float(end) - float(start), label="drop")
    for sec in analysis.get("sections") or []:
        add("section", sec["start"], float(sec["end"]) - float(sec["start"]), label=str(sec["label"]))
    markers.sort(key=lambda m: (m["time"], TYPE_ORDER[m["type"]]))
    counts = {k: 0 for k in TYPE_ORDER}
    for m in markers:
        counts[m["type"]] += 1
        n = counts[m["type"]]
        m["name"] = {"cut": f"Cut {n:03d}", "downbeat": f"Bar {n:03d}", "drop": f"Drop {n}",
                     "section": f"{m['label'].capitalize()} (section {n})"}[m["type"]]
    return markers


def _with_frames(markers: list[dict], fps: int, tc_start: int) -> list[dict]:
    out = []
    for m in markers:
        frame = seconds_to_frames(m["time"], fps)
        dur_frames = max(1, seconds_to_frames(m["time"] + m["duration"], fps) - frame)
        out.append({**m, "frame": frame, "duration_frames": dur_frames,
                    "timecode": frames_to_timecode(tc_start + frame, fps)})
    return out


def _fmt(value, digits):
    return "" if value is None else f"{value:.{digits}f}"


CSV_COLUMNS = ["time_s", "timecode", "type", "level_db", "bass", "label"]


def write_csv(markers: list[dict], path: Path) -> None:
    """``time_s, timecode, type, level_db, bass, label``.

    Point markers give one row (``cut``, ``downbeat``); spans give
    ``<type>_start`` and ``<type>_end`` rows (``drop_*``, ``section_*``) with
    the section label in ``label``.
    """
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMNS)
        for m in markers:
            if m["type"] not in SPAN_TYPES:
                w.writerow([f"{m['time']:.3f}", m["timecode"], m["type"], _fmt(m["level_db"], 2),
                            _fmt(m["bass"], 3), ""])
            else:
                end = m["time"] + m["duration"]
                label = m["label"] if m["type"] == "section" else ""
                w.writerow([f"{m['time']:.3f}", m["timecode"], f"{m['type']}_start", "", "", label])
                w.writerow([f"{end:.3f}", m["end_timecode"], f"{m['type']}_end", "", "", label])


def edl_text(markers: list[dict], fps: int, title: str) -> str:
    """CMX3600 EDL in the layout DaVinci Resolve uses for timeline markers.

    One event per marker on the record timeline (source = record), followed
    by a ``|C:<color> |M:<name> |D:<frames>`` marker comment line.
    """
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    for n, m in enumerate(markers, start=1):
        tc_in = m["timecode"]
        tc_out = m["out_timecode"]
        color = EDL_COLORS[m["type"]]
        lines.append(f"{n:03d}  001      V     C        {tc_in} {tc_out} {tc_in} {tc_out}  ")
        lines.append(f" |C:{color} |M:{m['name']} |D:{m['duration_frames']}")
        lines.append("")
    return "\n".join(lines)


def _rational(frames: int, fps: int) -> str:
    return "0s" if frames == 0 else f"{frames}/{fps}s"


def _audio_info(audio_path: str) -> tuple[int, int]:
    try:
        info = sf.info(audio_path)
        return int(info.samplerate), int(info.channels)
    except Exception:  # unreadable/unknown container: sensible defaults
        return 48000, 2


def media_src(audio_path: str, fcpxml_dir: str | Path, paths: str = "absolute") -> str:
    """``media-rep`` ``src``: absolute ``file://`` URI, or a URL relative to the FCPXML's folder.

    Final Cut Pro and Resolve find ``absolute`` media without help; a
    ``relative`` src keeps working when the export folder and the song move
    together (Resolve may ask to relink; the markers import either way).
    Falls back to absolute when no relative path exists (another drive).
    """
    if paths not in MEDIA_PATHS:
        raise ValueError(f"paths must be one of {MEDIA_PATHS}, got {paths!r}")
    audio = Path(audio_path).resolve()
    if paths == "relative":
        try:
            rel = os.path.relpath(audio, Path(fcpxml_dir).resolve())
        except ValueError:
            return audio.as_uri()
        return urllib.parse.quote(Path(rel).as_posix())
    return audio.as_uri()


def _merge_same_frame(markers: list[dict]) -> list[list[dict]]:
    """Group markers by frame (in order): Resolve keeps only one marker per frame, so they become one."""
    groups: dict[int, list[dict]] = {}
    for m in markers:
        groups.setdefault(m["frame"], []).append(m)
    return list(groups.values())


def _marker_note(m: dict) -> str | None:
    if m["level_db"] is not None:
        return f"level {m['level_db']:.2f} dB, bass {m['bass']:.3f}"
    if m["type"] in SPAN_TYPES:
        return f"{m['label']} {m['time']:.3f}-{m['time'] + m['duration']:.3f} s"
    if m["type"] == "downbeat":
        return "downbeat"
    return None


def fcpxml_tree(markers: list[dict], fps: int, tc_start: int, duration: float,
                audio_path: str, width: int, height: int, name: str, src: str | None = None) -> ET.ElementTree:
    """FCPXML 1.9: one audio asset-clip spanning the song, with a marker per cut, downbeat, drop and section.

    Markers on the same frame (a cut on a downbeat, a section starting on a
    cut) are written as one marker, names joined with `` / `` and notes with
    ``; ``, the longest duration kept: DaVinci Resolve allows one marker per
    frame and would drop the others on import. ``src`` is the media URL
    (default: the absolute ``file://`` URI of ``audio_path``).
    """
    total = max(1, seconds_to_frames(duration, fps))
    rate, channels = _audio_info(audio_path)
    root = ET.Element("fcpxml", version=FCPXML_VERSION)
    resources = ET.SubElement(root, "resources")
    fmt = {"id": "r1", "frameDuration": f"1/{fps}s", "width": str(width), "height": str(height)}
    if (width, height) == (1920, 1080) and fps in (24, 25, 30, 50, 60):
        fmt["name"] = f"FFVideoFormat1080p{fps}"
    ET.SubElement(resources, "format", fmt)
    asset = ET.SubElement(resources, "asset", {
        "id": "r2", "name": Path(audio_path).stem, "start": "0s", "duration": _rational(total, fps),
        "hasVideo": "0", "hasAudio": "1", "audioSources": "1",
        "audioChannels": str(channels), "audioRate": str(rate),
    })
    ET.SubElement(asset, "media-rep", kind="original-media", src=src or Path(audio_path).resolve().as_uri())

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name=name)
    project = ET.SubElement(event, "project", name=name)
    seq_rate = {44100: "44.1k", 32000: "32k", 88200: "88.2k", 96000: "96k"}.get(rate, "48k")
    sequence = ET.SubElement(project, "sequence", {
        "format": "r1", "duration": _rational(total, fps), "tcStart": _rational(tc_start, fps),
        "tcFormat": "NDF", "audioLayout": "stereo" if channels >= 2 else "mono", "audioRate": seq_rate,
    })
    spine = ET.SubElement(sequence, "spine")
    clip = ET.SubElement(spine, "asset-clip", {
        "ref": "r2", "name": Path(audio_path).stem, "offset": _rational(tc_start, fps),
        "start": "0s", "duration": _rational(total, fps), "audioRole": "music",
    })
    for group in _merge_same_frame(markers):
        frame = group[0]["frame"]
        if frame >= total:
            continue
        length = max(m["duration_frames"] for m in group)
        attrs = {"start": _rational(frame, fps),
                 "duration": _rational(min(length, total - frame), fps),
                 "value": " / ".join(m["name"] for m in group)}
        notes = [n for n in (_marker_note(m) for m in group) if n]
        if notes:
            attrs["note"] = "; ".join(notes)
        ET.SubElement(clip, "marker", attrs)
    ET.indent(root)
    return ET.ElementTree(root)


def write_fcpxml(tree: ET.ElementTree, path: Path) -> None:
    body = ET.tostring(tree.getroot(), encoding="unicode")
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + body + "\n",
                    encoding="utf-8")


JSX_SCRIPT = r"""// Adds the markers from markers.json (same folder) to the active After Effects comp.
// Selected layers get layer markers (relative to each layer's start time);
// with no layer selected, comp markers are added (After Effects 17.1 or newer).
(function () {
    function readJson(file) {
        file.encoding = "UTF-8";
        if (!file.open("r")) { return null; }
        var text = file.read();
        file.close();
        if (typeof JSON !== "undefined" && JSON.parse) { return JSON.parse(text); }
        return eval("(" + text + ")");
    }

    var here = new File($.fileName).parent;
    var file = new File(here.fsName + "/markers.json");
    if (!file.exists) { file = File.openDialog("Select markers.json"); }
    if (!file) { return; }
    var data = readJson(file);
    if (!data || !data.markers) { alert("Could not read markers from " + file.fsName); return; }

    var comp = app.project.activeItem;
    if (!(comp && comp instanceof CompItem)) { alert("Open a composition first."); return; }

    function makeMarker(m) {
        var mv = new MarkerValue(m.name);
        if (m.duration > 0) { mv.duration = m.duration; }
        var labels = {"cut": 8, "downbeat": 9, "drop": 1, "section": 2};
        try { mv.label = labels[m.type] || 8; } catch (e) {}
        return mv;
    }

    app.beginUndoGroup("Import beat-sync markers");
    var count = 0;
    var i, j;
    var layers = comp.selectedLayers;
    if (layers.length > 0) {
        for (j = 0; j < layers.length; j++) {
            var prop = layers[j].property("Marker");
            for (i = 0; i < data.markers.length; i++) {
                prop.setValueAtTime(layers[j].startTime + data.markers[i].time, makeMarker(data.markers[i]));
                count++;
            }
        }
    } else if (comp.markerProperty) {
        for (i = 0; i < data.markers.length; i++) {
            comp.markerProperty.setValueAtTime(data.markers[i].time, makeMarker(data.markers[i]));
            count++;
        }
    } else {
        alert("This After Effects version has no comp markers: select a layer and run again.");
    }
    app.endUndoGroup();
    if (count > 0) { alert("Added " + count + " markers."); }
})();
"""


def export_markers(
    analysis: dict, out_dir: str | Path, fps: int, audio_path: str,
    resolution: str = "1920x1080", timecode_start: str = "00:00:00:00", media_paths: str = "absolute",
) -> dict[str, Path]:
    """Write markers.csv, markers.edl, timeline.fcpxml, markers.json and import_markers.jsx.

    Times come from ``analysis`` (``cut_points``, optional ``downbeats``,
    ``drops``, ``sections`` and ``debug``); frames use the renderer's ``round(t * fps)`` and timecodes are
    non-drop ``HH:MM:SS:FF`` at ``fps`` offset by ``timecode_start``.
    ``media_paths`` (``absolute``/``relative``) picks the FCPXML media URL
    (``media_src``).
    """
    if media_paths not in MEDIA_PATHS:
        raise ValueError(f"media_paths must be one of {MEDIA_PATHS}, got {media_paths!r}")
    if fps <= 0:
        raise ValueError("fps must be positive")
    tc_start = parse_timecode(timecode_start, fps)
    width, height = (int(v) for v in resolution.split("x"))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    markers = _with_frames(collect_markers(analysis), fps, tc_start)
    for m in markers:
        m["out_timecode"] = frames_to_timecode(tc_start + m["frame"] + m["duration_frames"], fps)
        m["end_timecode"] = frames_to_timecode(
            tc_start + seconds_to_frames(m["time"] + m["duration"], fps), fps)

    name = Path(audio_path).stem
    paths = {key: out / fname for key, fname in (
        ("csv", CSV_NAME), ("edl", EDL_NAME), ("fcpxml", FCPXML_NAME), ("json", JSON_NAME), ("jsx", JSX_NAME))}
    write_csv(markers, paths["csv"])
    paths["edl"].write_text(edl_text(markers, fps, name), encoding="utf-8")
    write_fcpxml(fcpxml_tree(markers, fps, tc_start, float(analysis["duration"]), audio_path,
                             width, height, name, media_src(audio_path, out, media_paths)), paths["fcpxml"])
    payload = {
        "fps": fps, "timecode_start": timecode_start, "duration": float(analysis["duration"]),
        "audio": Path(audio_path).name,
        "markers": [{k: m[k] for k in ("name", "type", "label", "time", "duration", "frame",
                                         "duration_frames", "timecode", "level_db", "bass")}
                    for m in markers],
    }
    paths["json"].write_text(json.dumps(payload, indent=2), encoding="utf-8")
    paths["jsx"].write_text(JSX_SCRIPT, encoding="utf-8")
    return paths
