"""The short version: only the sentences a viewer needs, in a second project beside the full edit.

Claude writes the keep-list, .kdenlive_autocut/short.json, and shows it to the user before building:

    {"hook": [{"capture": "...", "start": 630.4, "end": 642.5, "chapter": "Windows wins?!"}],
     "keep": [{"capture": "...", "start": 760.0, "end": 790.1,
               "say": "what is said", "why": "why it stays",
               "caption": "sudo apt update", "zoom": [592, 136, 1696],
               "chapter": "Update and driver", "subscribe": false},
              {"capture": "...", "start": 824.0, "end": 853.0, "wait": true, "why": "the update runs"}]}

Pieces play in the listed order, the hook first. Inside each, whatever the full edit list cuts is
cut here too, and waits are cut down to their last few seconds.
"""
import hashlib
import json
import subprocess
from dataclasses import dataclass, fields
from pathlib import Path

from .cuts import read_cover, read_edl, read_notes
from .kdenlive import FPS, _lengths, arranged, covered, layout, project_path, sources, warped, write_project
from .media import discover, work_dir
from .youtube import stamp

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


@dataclass(frozen=True)
class Keep:
    capture: str
    start: float
    end: float
    say: str = ""
    why: str = ""
    caption: str = ""
    zoom: tuple | None = None  # x, y, width of the part of the 1920x1080 picture to fill the screen with
    chapter: str = ""
    subscribe: bool = False
    wait: bool = False  # picture only: the whole range played fast, its end kept, no voice


def keep_path(folder):
    return work_dir(folder) / "short.json"


def short_path(folder):
    full = project_path(folder)
    return full.with_name(full.name.replace("-edit.kdenlive", "-short.kdenlive"))


def read_keep(path) -> tuple:
    """(hook, keep) lists of Keep."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"{path} is not a valid keep-list: {e}") from None
    names = {f.name for f in fields(Keep)}
    out = []
    for key in ("hook", "keep"):
        items = []
        for n, d in enumerate(data.get(key, []), 1):
            where = f"{path}, {key} {n}"
            unknown = set(d) - names
            if unknown or not {"capture", "start", "end"} <= set(d):
                raise ValueError(f"{where}: needs capture, start and end; unknown: {', '.join(sorted(unknown)) or '-'}")
            k = Keep(**{**d, "zoom": tuple(d["zoom"]) if d.get("zoom") else None})
            if not 0 <= k.start < k.end:
                raise ValueError(f"{where} ({k.capture} at {k.start} s): end must be after start")
            if k.zoom:
                x, y, w = k.zoom
                if not (0 <= x and 0 <= y and 0 < w <= 1920 and x + w <= 1920 and y + w * 9 / 16 <= 1080):
                    raise ValueError(f"{where}: zoom {list(k.zoom)} must lie inside the 1920x1080 picture")
            items.append(k)
        out.append(items)
    return tuple(out)


def _parts(item, segments, cfg):
    """(start, end, speed) in seconds of what plays of one item, following the full edit list."""
    if item.wait:
        a, b = item.start, item.end
        speed = round(min(max((b - a) / cfg.short_wait, 1.0), cfg.max_speed), 2)
        return [(max(a, b - cfg.short_wait * speed), b, speed)]
    parts = []
    for s in sorted((s for s in segments if s.capture == item.capture), key=lambda s: s.start):
        a, b = max(s.start, item.start), min(s.end, item.end)
        if b - a < 1 / FPS or s.action == "cut":
            continue
        if s.action == "speed":
            speed = min(max(s.speed, (b - a) / cfg.short_wait), cfg.max_speed)
            if (b - a) / speed > cfg.short_wait:  # too long even at full speed: keep its end, where the result is
                a = b - cfg.short_wait * speed
            parts.append((a, b, round(speed, 2)))
        else:
            parts.append((a, b, 1.0))
    return parts


def short_layout(folder, keep=None, cfg=None, edl=None):
    """(pieces, total frames, marks, captions) as layout() gives them, for the keep-list."""
    folder = Path(folder).absolute()
    hook, items = read_keep(keep or keep_path(folder))
    edl = Path(edl) if edl else work_dir(folder) / "edl.json"
    segments = read_edl(edl)
    caps = {c.path.name: c for c in arranged(discover(folder), segments)}
    unknown = {k.capture for k in [*hook, *items]} - set(caps)
    if unknown:
        raise ValueError(f"the keep-list names recordings that are not in the folder: {', '.join(sorted(unknown))}")
    pieces, captions, at = [], [], 0
    marks = {"chapters": {}, "subscribe": None}
    for is_hook, item in [(True, k) for k in hook] + [(False, k) for k in items]:
        cap = caps[item.capture]
        video, voice = sources(cap)
        last = min(_lengths(video)["video"], _lengths(voice)["audio"])
        begin = at
        if item.chapter:
            marks["chapters"].setdefault(at, item.chapter)
        if item.subscribe and marks["subscribe"] is None:
            marks["subscribe"] = at
        for a, b, speed in _parts(item, segments, cfg):
            start, end = round(a * FPS), min(round(b * FPS), last)
            first, length = warped(start, end, speed)
            length = min(length, int(last / speed) - first)
            if length >= 1:
                pieces.append(dict(capture=cap, start=start, end=end, speed=speed, at=at, length=length,
                                   hook=is_hook, zoom=item.zoom, silent=item.wait))
                at += length
        if item.caption and at > begin:
            captions.append((begin, min(at - begin, round(cfg.caption_seconds * FPS)), item.caption))
    if not pieces:
        raise ValueError("the keep-list leaves nothing to show")
    marks["chapters"] = {pos: name for pos, name in marks["chapters"].items() if pos < at}
    return covered(pieces, read_cover(edl)), at, marks, captions


def caption_png(folder, text) -> Path:
    """A see-through 1920x1080 picture with the command in a dark box at the bottom left."""
    out_dir = Path(folder) / "captions"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{hashlib.md5(text.encode()).hexdigest()[:12]}.png"
    if out.exists():
        return out
    words = out_dir / f"{out.stem}.txt"
    words.write_text(f"$ {text}")  # read from a file, so quotes and colons need no escaping
    size = 48 if len(text) <= 56 else max(28, 48 * 56 // len(text))
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=c=black@0.0:s=1920x1080,format=rgba",
                    "-vf", f"drawtext=fontfile={FONT}:textfile={words}:fontsize={size}:fontcolor=0x7CE38B:"
                    "x=90:y=h-170:box=1:boxcolor=0x141413@0.88:boxborderw=26",
                    "-frames:v", "1", str(out)], check=True, capture_output=True)
    return out


def build_short(folder, cfg, keep=None, out=None, edl=None) -> Path:
    folder = Path(folder).absolute()
    pieces, total, marks, captions = short_layout(folder, keep, cfg, edl)
    pictures = [(at, length, caption_png(work_dir(folder), text)) for at, length, text in captions]
    notes = read_notes(Path(edl) if edl else work_dir(folder) / "edl.json")
    return write_project(folder, cfg, pieces, {}, total, marks, Path(out) if out else short_path(folder), pictures, notes)


def plan(folder, cfg, keep=None, edl=None) -> str:
    """The keep-list as it will play, to show the user before building."""
    folder = Path(folder).absolute()
    hook, items = read_keep(keep or keep_path(folder))
    pieces, total, marks, captions = short_layout(folder, keep, cfg, edl)
    full = layout(folder, edl)[2]
    target = max(cfg.short_min * FPS, cfg.short_share * full)
    lines = [f"Short version: {stamp(total / FPS)} (full edit {stamp(full / FPS)}, target about "
             f"{stamp(target / FPS)})", ""]
    for item, at in zip(hook + items, _starts(pieces, hook + items)):
        head = "HOOK " if item in hook else ""
        if item.chapter:
            lines.append(f"== {item.chapter}")
        lines.append(f"{stamp(at / FPS)}  {head}{item.capture} {item.start:.1f}-{item.end:.1f}  {item.say}")
        extra = [f"why: {item.why}"] if item.why else []
        extra += [f"caption: {item.caption}"] if item.caption else []
        extra += [f"zoom: {list(item.zoom)}"] if item.zoom else []
        extra += ["subscribe here"] if item.subscribe else []
        if extra:
            lines.append("       " + " | ".join(extra))
    if total > 1.5 * target:
        lines += ["", "WARNING: much longer than the target; leave more out."]
    return "\n".join(lines)


def _starts(pieces, items):
    """Where each item starts in the short version, in frames."""
    out, n = [], 0

    def mine(p, item):
        return p["capture"].path.name == item.capture and item.start * FPS - 1 <= p["start"] < item.end * FPS

    for item in items:
        first = next((i for i in range(n, len(pieces)) if mine(pieces[i], item)), None)
        if first is None:
            out.append(out[-1] if out else 0)
            continue
        out.append(pieces[first]["at"])
        n = first
        while n < len(pieces) and mine(pieces[n], item):  # only this item's own run of pieces
            n += 1
    return out
