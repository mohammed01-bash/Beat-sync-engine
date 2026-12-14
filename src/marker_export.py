"""Export cut times (and drop sections) as editor markers: CSV, EDL, FCPXML, JSON + AE script."""

from __future__ import annotations

import csv
import json
import re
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
FCPXML_VERSION = "1.9"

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
    """Interior cuts plus drop sections from an ``analyze_beats`` result.

    Each marker: ``type`` (``cut``/``drop``), ``time``, ``duration`` (seconds,
    ``0`` for cuts), ``level_db`` and ``bass`` (from the debug rows of kept
    candidates when available, else ``None``). Sorted by time; cuts first on ties.
    """
    rows = {}
    for row in analysis.get("debug") or []:
        if row.get("kept"):
            rows[round(float(row["time"]), 6)] = row
    markers = []
    for t in analysis["cut_points"][1:-1]:
        row = rows.get(round(float(t), 6))
        markers.append({
            "type": "cut", "time": float(t), "duration": 0.0,
            "level_db": None if row is None else float(row["level_db"]),
            "bass": None if row is None else float(row["bass"]),
        })
    for start, end in analysis.get("drops") or []:
        markers.append({"type": "drop", "time": float(start), "duration": float(end) - float(start),
                        "level_db": None, "bass": None})
    markers.sort(key=lambda m: (m["time"], m["type"] != "cut"))
    cut_n = drop_n = 0
    for m in markers:
        if m["type"] == "cut":
            cut_n += 1
            m["name"] = f"Cut {cut_n:03d}"
        else:
            drop_n += 1
            m["name"] = f"Drop {drop_n}"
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


def write_csv(markers: list[dict], path: Path) -> None:
    """``time_s, timecode, type, level_db, bass``; a drop gives ``drop_start`` and ``drop_end`` rows."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time_s", "timecode", "type", "level_db", "bass"])
        for m in markers:
            if m["type"] == "cut":
                w.writerow([f"{m['time']:.3f}", m["timecode"], "cut", _fmt(m["level_db"], 2), _fmt(m["bass"], 3)])
            else:
                end = m["time"] + m["duration"]
                w.writerow([f"{m['time']:.3f}", m["timecode"], "drop_start", "", ""])
                w.writerow([f"{end:.3f}", m["end_timecode"], "drop_end", "", ""])


def edl_text(markers: list[dict], fps: int, title: str) -> str:
    """CMX3600 EDL in the layout DaVinci Resolve uses for timeline markers.

    One event per marker on the record timeline (source = record), followed
    by a ``|C:<color> |M:<name> |D:<frames>`` marker comment line.
    """
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    for n, m in enumerate(markers, start=1):
        tc_in = m["timecode"]
        tc_out = m["out_timecode"]
        color = CUT_COLOR if m["type"] == "cut" else DROP_COLOR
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


def fcpxml_tree(markers: list[dict], fps: int, tc_start: int, duration: float,
                audio_path: str, width: int, height: int, name: str) -> ET.ElementTree:
    """FCPXML 1.9: one audio asset-clip spanning the song, with a marker per cut/drop."""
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
    ET.SubElement(asset, "media-rep", kind="original-media", src=Path(audio_path).resolve().as_uri())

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
    for m in markers:
        if m["frame"] >= total:
            continue
        attrs = {"start": _rational(m["frame"], fps),
                 "duration": _rational(min(m["duration_frames"], total - m["frame"]), fps),
                 "value": m["name"]}
        if m["level_db"] is not None:
            attrs["note"] = f"level {m['level_db']:.2f} dB, bass {m['bass']:.3f}"
        elif m["type"] == "drop":
            attrs["note"] = f"drop {m['time']:.3f}-{m['time'] + m['duration']:.3f} s"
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
        try { mv.label = (m.type === "drop") ? 1 : 8; } catch (e) {}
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
    resolution: str = "1920x1080", timecode_start: str = "00:00:00:00",
) -> dict[str, Path]:
    """Write markers.csv, markers.edl, timeline.fcpxml, markers.json and import_markers.jsx.

    Times come from ``analysis`` (``cut_points``, optional ``drops`` and
    ``debug``); frames use the renderer's ``round(t * fps)`` and timecodes are
    non-drop ``HH:MM:SS:FF`` at ``fps`` offset by ``timecode_start``.
    """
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
                             width, height, name), paths["fcpxml"])
    payload = {
        "fps": fps, "timecode_start": timecode_start, "duration": float(analysis["duration"]),
        "audio": Path(audio_path).name,
        "markers": [{k: m[k] for k in ("name", "type", "time", "duration", "frame", "duration_frames",
                                         "timecode", "level_db", "bass")} for m in markers],
    }
    paths["json"].write_text(json.dumps(payload, indent=2), encoding="utf-8")
    paths["jsx"].write_text(JSX_SCRIPT, encoding="utf-8")
    return paths
