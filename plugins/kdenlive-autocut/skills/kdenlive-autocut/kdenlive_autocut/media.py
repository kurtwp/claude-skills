"""Finding captures and talking to ffmpeg/ffprobe. Subprocess calls are always argument lists."""
import json
import os
import re
import subprocess
from pathlib import Path

from .types import Capture

WORK = ".kdenlive_autocut"
OLD_WORK = ".homelab_edit"  # the name before the skill was renamed; folders edited then keep it
CONVERTED = "-30fps"
EXTENSIONS = {".mp4", ".mkv"}
# OBS: 2026-12-12 13-06-27   SimpleScreenRecorder: 2026-06-20_15.39.08
TIMESTAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)[ _T](\d\d)[-.:](\d\d)[-.:](\d\d)")


def probe(path) -> dict:
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    data = json.loads(raw)
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    return {
        "duration": float(data["format"].get("duration", 0)),
        "audio_streams": sum(s["codec_type"] == "audio" for s in streams),
        "width": video.get("width"),
        "height": video.get("height"),
        "codec": video.get("codec_name"),
        "r_frame_rate": video.get("r_frame_rate"),
        "avg_frame_rate": video.get("avg_frame_rate"),
        "streams": streams,
    }


def _stamp(path):
    m = TIMESTAMP.search(path.name)
    return m.groups() if m else None


def _classify(folder):
    """Split the videos in a folder into (captures, [(path, why it was skipped)])."""
    files = sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)
    stems = {p.stem for p in files}
    mp4_stems = {p.stem for p in files if p.suffix.lower() == ".mp4"}
    any_stamped = any(_stamp(p) for p in files)
    used, skipped = [], []
    for p in files:
        if p.stem.endswith(CONVERTED) and p.stem.removesuffix(CONVERTED) in stems:
            skipped.append((p, "converted copy of another file"))
        elif p.suffix.lower() == ".mkv" and p.stem in mp4_stems:
            skipped.append((p, "same recording as the .mp4"))
        elif any_stamped and not _stamp(p):
            skipped.append((p, "no recording time in its name; looks like a finished video"))
        else:
            used.append(p)
    used.sort(key=_stamp if any_stamped else lambda p: p.stat().st_mtime)
    return used, skipped


def discover(folder) -> list[Capture]:
    caps = []
    for i, p in enumerate(_classify(folder)[0], 1):
        info = probe(p)
        caps.append(Capture(p.absolute(), i, info["duration"], info["audio_streams"]))
    return caps


def skipped_files(folder):
    return _classify(folder)[1]


def work_dir(folder) -> Path:
    old = Path(folder).absolute() / OLD_WORK
    d = old if old.is_dir() else Path(folder).absolute() / WORK
    d.mkdir(exist_ok=True)
    return d


def is_fresh(output, *inputs) -> bool:
    output = Path(output)
    if not output.exists() or output.stat().st_size == 0:
        return False
    made = output.stat().st_mtime
    return all(made >= Path(i).stat().st_mtime for i in inputs)


def ffmpeg_to(output, args):
    """Run ffmpeg writing to a temporary name first, so an interrupted run never looks finished."""
    output = Path(output)
    part = output.with_name(f"{output.stem}.part{output.suffix}")
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args), str(part)],
                       check=True, capture_output=True, text=True)
        os.replace(part, output)
    finally:
        part.unlink(missing_ok=True)
    return output
