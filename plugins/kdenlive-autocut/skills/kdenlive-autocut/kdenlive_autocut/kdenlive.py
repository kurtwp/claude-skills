"""Turn the edit list into a Kdenlive project.

template.kdenlive is a project saved in Kdenlive 26.08.3. Its profile, tracks, mixers and
document settings are reused as they are; only clips, guides, groups and ids are replaced.
"""
import hashlib
import json
import math
import os
import subprocess
import time
import uuid
from dataclasses import replace
from pathlib import Path

from lxml import etree

from .audio import loud_voice
from .characters import choose_schemes, mouth_shapes, quiet_side, schemes, read_characters, rect, suggest, talking_clip
from .characters import talking_pictures, timeline_frame, voice_levels, with_buddy, write_characters
from .characters import picture as character_picture
from .cuts import read_cover, read_edl, read_hook, read_notes, read_order
from .media import CONVERTED, discover, probe, work_dir
from .overlays import overlay_times
from . import zoom
from .transcribe import read_words
from .types import Segment

TEMPLATE = Path(__file__).resolve().parent / "template.kdenlive"
FPS = 30
# template tractor for each track, bottom to top, and the track number Kdenlive uses in groups
TRACKS = {"A3": 0, "A2": 1, "A1": 2, "V1": 3, "V2": 4}
AV, AUDIO, IMAGE = "0", "1", "2"  # kdenlive:clip_type
CHAPTER_GUIDE, CAPTURE_GUIDE, CHARACTER_GUIDE, CHECK_GUIDE = 1, 2, 4, 8  # guide colours: blue, green, yellow, red
ZOOM_GUIDE = 0  # purple


def frames(timecode):
    h, m, s = timecode.split(":")
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * FPS)


def timecode(n):
    ms = round(n * 1000 / FPS)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def project_path(folder):
    folder = Path(folder).absolute()
    return folder / f"{folder.name}-edit.kdenlive"


def arranged(captures, segments):
    """The captures in video order: the order in which the edit list first mentions them."""
    names = list(dict.fromkeys(s.capture for s in segments))
    used = sorted((c for c in captures if c.path.name in names), key=lambda c: names.index(c.path.name))
    unused = [c for c in captures if c.path.name not in names]
    return [replace(c, order=n) for n, c in enumerate([*used, *unused], 1)]


def complete(segments, cap):
    """The segments of one capture in order, with anything the edit list skips shown as a flagged cut."""
    mine = sorted((s for s in segments if s.capture == cap.path.name), key=lambda s: s.start)
    if not mine:
        return []
    out, at = [], 0.0
    for s in [*mine, None]:
        start = s.start if s else cap.duration
        if s and out and s.start < at - 0.001:
            raise ValueError(f"the edit list has segments that overlap in {cap.path.name} at {s.start} s")
        if start - at > 0.05:
            out.append(Segment(cap.path.name, at, start, "cut", 1.0, "missing from the edit list", True))
        if s:
            out.append(s)
            at = s.end
    return out


def runs(captures, segments, order="first mention"):
    """(capture, its segments) in playing order. By default each recording plays whole where the edit list
    first names it; with "as listed" the segments play in list order, so the video can go back to a recording."""
    if order != "as listed":
        return [(cap, complete(segments, cap)) for cap in captures]
    by_name = {c.path.name: c for c in captures}
    ordered = []
    for cap in captures:  # each recording's own segments, gaps included, follow the segment before them
        mine, n = complete(segments, cap), 0
        for i, s in enumerate(mine):
            if s in segments:
                n = segments.index(s)
            ordered.append((n + (0.5 if s not in segments else 0), i, s))
    out = []
    for _, _, s in sorted(ordered, key=lambda x: (x[0], x[1])):
        if out and out[-1][0].path.name == s.capture:
            out[-1][1].append(s)
        else:
            out.append((by_name[s.capture], [s]))
    return out


def warped(start, end, speed):
    """(first frame, length) of source frames start..end once sped up, never reaching outside them."""
    first = math.ceil(round(start / speed, 6))
    return first, math.floor(round(end / speed, 6)) - first


def layout(folder, edl=None):
    """Place the edit list on the timeline.

    Returns (pieces, guides, total frames, marks); a piece is a dict with the capture, its source frames
    start..end, its speed, its timeline position `at`, its `length` and whether it is part of the `hook`.
    marks holds the "chapters" ({frame: name}) and the frame where the edit list asks for the
    "subscribe" animation (None if it does not).
    """
    captures = discover(folder)
    edl = Path(edl) if edl else work_dir(folder) / "edl.json"
    segments, hook = read_edl(edl), read_hook(edl)
    unknown = {s.capture for s in [*segments, *hook]} - {c.path.name for c in captures}
    if unknown:
        raise ValueError(f"the edit list names recordings that are not in the folder: {', '.join(sorted(unknown))}")
    pieces, guides, at = [], {}, 0
    marks = {"chapters": {}, "subscribe": None}

    def guide(text, kind):
        old = guides.get(at)
        guides[at] = (f"{old[0]} | {text}", old[1]) if old else (text, kind)

    def last_frame(cap):
        video, voice = sources(cap)
        return min(_lengths(video)["video"], _lengths(voice)["audio"])

    by_name = {c.path.name: c for c in arranged(captures, segments)}
    for h in hook:  # the cold open, played as it was recorded
        cap = by_name[h.capture]
        start, end = round(h.start * FPS), min(round(h.end * FPS), last_frame(cap))
        if end - start >= 1:
            if h.chapter:
                marks["chapters"].setdefault(at, h.chapter)
            pieces.append(dict(capture=cap, start=start, end=end, speed=1.0, at=at, length=end - start, hook=True))
            at += end - start

    for cap, mine in runs(arranged(captures, segments), segments, read_order(edl)):
        if not any(s.action != "cut" for s in mine):
            continue
        guide(f"Capture {cap.order}: {cap.path.name}", CAPTURE_GUIDE)
        last = last_frame(cap)
        previous, ended = None, False
        for s in mine:
            start, end = round(s.start * FPS), min(round(s.end * FPS), last)
            speed = s.speed if s.action == "speed" else 1.0
            first, length = warped(start, end, speed)
            length = min(length, int(last / speed) - first)
            joined = (previous and pieces and previous.action == s.action == "keep" and not s.flag
                      and pieces[-1]["end"] == start)
            previous = s
            if s.chapter:
                marks["chapters"][at] = s.chapter
            if s.subscribe and marks["subscribe"] is None:
                marks["subscribe"] = at
            if s.flag:
                guide(f"Check: {s.reason}", CHECK_GUIDE)
            if s.action == "cut":
                continue
            if length >= 1:
                if joined:
                    pieces[-1]["end"] = end
                    pieces[-1]["length"] += length
                else:
                    pieces.append(dict(capture=cap, start=start, end=end, speed=speed, at=at, length=length, hook=False))
                at += length
            if round(s.end * FPS) > last + 3 and not ended:
                ended = True
                guide("Check: sound goes on after the picture ends", CHECK_GUIDE)
    if not pieces:
        raise ValueError("the edit list leaves nothing to show")
    # a check at the very end would sit past the last frame
    for pos in [p for p in guides if p >= at]:
        text, kind = guides.pop(pos)
        guides[at - 1] = (f"{guides[at - 1][0]} | {text}", guides[at - 1][1]) if at - 1 in guides else (text, kind)
    marks["chapters"] = {pos: name for pos, name in marks["chapters"].items() if pos < at}
    return covered(pieces, read_cover(edl)), guides, at, marks


def covered(pieces, covers):
    """Split pieces where a cover starts or ends; the covered parts get the picture as "cover"."""
    out = []
    for p in pieces:
        cuts = []
        for c in covers:
            if c["capture"] != p["capture"].path.name:
                continue
            first, last = (min(max(math.ceil((round(t * FPS) - p["start"]) / p["speed"]), 0), p["length"])
                           for t in (c["start"], c["end"]))
            if first < last:
                cuts.append((first, last, c["picture"]))
        at = 0
        for first, last, picture in sorted(cuts) + [(p["length"], p["length"], None)]:
            for a, b, pic in ((at, max(first, at), None), (max(first, at), last, picture)):
                if b > a:
                    start = p["start"] + round(a * p["speed"]) if a else p["start"]
                    end = p["start"] + round(b * p["speed"]) if b < p["length"] else p["end"]
                    out.append({**p, "at": p["at"] + a, "length": b - a, "start": start, "end": end, "cover": pic})
            at = max(at, last)
    return out


def _lengths(path, info=None):
    """Frames in each kind of stream of a file; "all" is the longest."""
    info = info or probe(path)
    found = {}
    for s in info["streams"]:
        found.setdefault(s["codec_type"], int(float(s.get("duration") or info["duration"]) * FPS + 0.01))
    return {**found, "all": max(found.values())}


def sources(cap):
    """(converted video, cleaned voice) of a capture."""
    stem = work_dir(cap.path.parent) / cap.path.stem
    found = Path(f"{stem}{CONVERTED}.mp4"), Path(f"{stem}-voice-clean.wav")
    for f in found:
        if not f.exists():
            raise ValueError(f"{f.name} is missing; run the earlier steps first")
    return found


def build(folder, cfg, edl=None, out=None) -> Path:
    """Make the project; edl and out choose another edit list and project file than the usual ones."""
    folder = Path(folder).absolute()
    pieces, guides, total, marks = layout(folder, edl)
    edl = Path(edl) if edl else work_dir(folder) / "edl.json"
    zooms = zoom.plan(folder, cfg, pieces, FPS)
    return write_project(folder, cfg, pieces, guides, total, marks, Path(out) if out else project_path(folder),
                         notes=read_notes(edl), characters=_characters(folder, cfg, edl, pieces, total), zooms=zooms)


def _characters(folder, cfg, edl, pieces, total):
    """(frame, length, picture, rect, label) of each character placement; suggested and saved on first build."""
    if not cfg.characters:
        return []
    if not any(schemes(cfg.characters, role) for role in ("presenter", "helper")):
        raise ValueError(f"the characters folder {cfg.characters} has no presenter-<scheme>-<pose>.png or "
                         "helper-<scheme>-<pose>.png pictures (see config.toml)")
    placements = read_characters(edl)
    if placements is None:
        work = work_dir(folder)
        words = {}
        for cap in discover(folder):
            path = work / f"{cap.path.stem}-words.json"
            words[cap.path.name] = read_words(path) if path.exists() else []
        placements = suggest(read_edl(edl), words, cfg)
        write_characters(edl, placements)
    chosen = choose_schemes(cfg.characters, work_dir(folder))
    by_name = {p["capture"].path.name: p["capture"] for p in pieces}
    out = []
    starts = [f for c in placements if (f := timeline_frame(pieces, c["capture"], float(c["time"]), FPS)) is not None]
    for c in placements:
        at = timeline_frame(pieces, c["capture"], float(c["time"]), FPS)
        if at is None:
            print(f"Character {c['who']} at {c['capture']} {c['time']}s left out: that part is cut")
            continue
        role = "helper" if c["who"] == "helper" else "presenter"
        pose = c.get("pose") or ("up" if role == "helper" else "wave")
        talk = None  # the presenter's pictures with the mouth closed, half and wide open, if there are such
        if c["who"] == "buddy":
            png = character_picture(cfg.characters, "buddy", "", pose)
        else:
            png = character_picture(cfg.characters, role, chosen.get(role, ""), pose)
            talk = talking_pictures(png) if png and role == "presenter" else None
            if png and c["who"] == "presenter+buddy":
                buddy = character_picture(cfg.characters, "buddy", "", pose)
                if buddy:
                    together = [with_buddy(p, buddy, work_dir(folder) / f"characters-{p.stem}-buddy.png")
                                for p in (talk or [png])]
                    png, talk = together[0], (together if talk else None)
        if png is None:
            print(f"Character {c['who']} left out: no picture for it in {cfg.characters}")
            continue
        height = cfg.helper_height if role == "helper" else cfg.presenter_height
        seconds = float(c.get("seconds") or (cfg.helper_seconds if role == "helper" else cfg.character_seconds))
        length = min(round(seconds * FPS), total - at)
        later = [f for f in starts if f > at]
        if later:  # make way for the next character, half a second before it comes
            length = min(length, min(later) - at - FPS // 2)
        video = sources(by_name[c["capture"]])[0]
        side = c.get("side") or quiet_side(video, float(c["time"]), *rect(png, height, "left")[2:])
        label = f"Character: {c['who']}" + (f" ({c['note']})" if c.get("note") else "")
        shown = png
        if talk and length > 0:  # the mouth follows the voice heard while the presenter is on screen
            shapes = mouth_shapes(voice_levels(pieces, at, length, lambda cap: loud_voice(sources(cap)[1], cfg), FPS))
            if any(shapes):
                shown = talking_clip(talk, shapes, work_dir(folder), FPS)
        out.append((at, length, shown, rect(png, height, side), label))
    print(f"Characters: presenter {chosen.get('presenter', '-')}, helper {chosen.get('helper', '-')}; "
          f"{len(out)} placed (yellow guides)")
    return out


def write_project(folder, cfg, pieces, guides, total, marks, out, captions=(), notes=None, characters=(), zooms=()) -> Path:
    """Save pieces as a project; captions are (frame, length, picture) shown over the video.

    A piece with a `zoom` (x, y, width of the part of the 1920x1080 picture to fill the screen with)
    is shown enlarged. With chapter_cards on, each chapter (but a hook's) gets a card for a few seconds,
    moved past the icon or subscribe animation if they meet. A caption waits for a card to go; one that would
    overlap the icon or subscribe animation is left out.
    """
    project = _Project(folder)
    groups = []
    showing = []  # the picture covering the video now: [picture, first frame, end frame]

    def show():
        if showing:
            project.place("V1", showing[0], IMAGE, showing[1], 0, showing[2] - showing[1])
            showing.clear()

    for p in pieces:
        video, voice = sources(p["capture"])
        voice = loud_voice(voice, cfg)
        if p.get("cover"):
            if not (showing and showing[0] == p["cover"] and showing[2] == p["at"]):
                show()
                showing.extend([p["cover"], p["at"], p["at"]])
            showing[2] = p["at"] + p["length"]
            project.place("A1", voice, AUDIO, p["at"], p["start"], p["length"], p["speed"])
            continue
        show()
        placed = {}
        for track, source, kind in (("V1", video, AV), ("A1", voice, AUDIO), ("A2", video, AV)):
            if track != "A1" or not p.get("silent"):
                placed[track] = project.place(track, source, kind, p["at"], p["start"], p["length"], p["speed"])
        if p.get("zoom") and placed["V1"] is not None:
            x, y, w = p["zoom"]
            s = 1920 / w
            _position(project, placed["V1"], (round(-x * s), round(-y * s), round(1920 * s), round(1080 * s)))
        if p.get("zooms") and placed["V1"] is not None:
            entry = placed["V1"]
            keys = ";".join(zoom.keyframes(a, b, rect, round(cfg.zoom_ease * FPS), timecode) for a, b, rect in p["zooms"])
            e = project.effect(entry, "qtblend", "qtblend", {
                "rotate_center": "1", "compositing": "0", "distort": "0", "rect": keys,
                "rotation": f"{timecode(0)}=0", "kdenlive:zoom": "1"})
            e.set("in", entry.get("in"))
            e.set("out", entry.get("out"))
        original = placed["A2"]
        picture = _leaf("V1", p["at"]) if original is None else _pair("A2", "V1", p["at"])
        if not p.get("silent"):
            groups.append({"children": [picture, _leaf("A1", p["at"])], "type": "Normal"})
        elif original is not None:
            groups.append(picture)

    show()
    subscribe = None if marks["subscribe"] is None else marks["subscribe"] / FPS
    overlays = []
    for kind, start in overlay_times(total / FPS, cfg, subscribe):
        at = round(start * FPS)
        length = round(cfg.icon_seconds * FPS) if kind == "icon" else project.source(cfg.subscribe, AV)["lengths"]["video"]
        overlays.append((at, at + length, kind, None))
    taken = list(overlays)
    if cfg.chapter_cards:
        for at, length, picture in chapter_cards(work_dir(folder), cfg, marks, pieces, notes or {}):
            for a, b, *_ in sorted(taken):
                if at < b and at + length > a:
                    at = b
            if at + length <= total:
                overlays.append((at, at + length, "card", picture))
                taken.append((at, at + length))
    cards = [(a, b) for a, b, kind, _ in overlays if kind == "card"]
    for at, length, picture in captions:
        end = at + length
        for a, b in sorted(cards):  # a command caption waits for a chapter card to go, and makes way for the next
            if a <= at < b:
                at = b
            elif at < a < end:
                end = a
        length = end - at
        if length < FPS:
            continue
        if all(at + length <= a or at >= b for a, b, *_ in taken):
            overlays.append((at, at + length, "caption", picture))
            taken.append((at, at + length))
    placed_characters = []
    for at, length, picture, where, label in characters:
        coming = [a for a, b, *_ in taken if at < a < at + length]
        if coming:  # something comes up while it is showing: go half a second before, if 2 seconds are left
            length = min(length, min(coming) - at - FPS // 2)
            if length < 2 * FPS:
                length = 0
        if length < FPS or any(at < b and at + length > a for a, b, *_ in taken):
            print(f"{label} at frame {at} left out: something else is showing there")
            continue
        overlays.append((at, at + length, "character", (picture, where)))
        taken.append((at, at + length))
        placed_characters.append((at, label))
    for at, end, kind, picture in sorted(overlays):
        if kind == "character":
            kind = IMAGE if Path(picture[0]).suffix.lower() == ".png" else AV  # a talking presenter is a clip
            _pop(project, project.place("V2", picture[0], kind, at, 0, end - at), picture[1], end - at)
        elif kind == "icon":
            _icon(project, cfg, at)
        elif kind == "subscribe":
            _subscribe(project, cfg, at)
            groups.append(_pair("A3", "V2", at))
        else:
            project.place("V2", picture, IMAGE, at, 0, end - at)

    if cfg.end_screen:  # after everything else, so nothing is placed over it
        lengths = project.source(cfg.end_screen, AV)["lengths"]
        length = min(lengths["video"], lengths.get("audio", lengths["video"]))
        project.place("V1", cfg.end_screen, AV, total, 0, length)
        if "audio" in lengths:
            project.place("A3", cfg.end_screen, AV, total, 0, length)
            groups.append(_pair("A3", "V1", total))
        total += length

    out = Path(out).absolute()
    if out.exists():  # it may hold the user's own edits
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(out.stat().st_mtime))
        os.replace(out, work_dir(folder) / f"{out.stem}-{stamp}.kdenlive")
    shown = [(pos, text, kind) for pos, (text, kind) in guides.items()]
    shown += [(pos, name, CHAPTER_GUIDE) for pos, name in marks["chapters"].items()]
    shown += [(pos, label, CHARACTER_GUIDE) for pos, label in placed_characters]
    shown += [(pos, label, ZOOM_GUIDE) for pos, label in zooms]
    kept, used = [], set()
    for pos, text, kind in sorted(shown, key=lambda g: (g[0], g[2] != CHAPTER_GUIDE)):
        while pos in used:  # Kdenlive keeps one guide per frame: the chapter keeps it, the others move along
            pos += 1
        used.add(pos)
        kept.append((pos, text, kind))
    project.save(out, total, kept, groups)
    return out


CARD_STYLE = "2"  # change to redraw cached cards after changing how they look
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def chapter_cards(folder, cfg, marks, pieces, notes):
    """(frame, length, picture) of a small card at each chapter start, numbered; none for the hook, nor where
    the chapter starts on a cover picture."""
    hook_end = max((p["at"] + p.get("length", 0) for p in pieces if p.get("hook")), default=0)
    length = round(cfg.chapter_card_seconds * FPS)
    out, number = [], 0
    for at, name in sorted(marks["chapters"].items()):
        if at < hook_end:
            continue
        here = next((p for p in pieces if p["at"] <= at < p["at"] + p.get("length", 0)), {})
        if here.get("cover"):  # a picture of our own is showing: it says what the chapter is
            continue
        number += 1  # counts the cards shown, so they run 1, 2, 3 without gaps
        out.append((at, length, chapter_card_png(folder, number, name, notes.get(name, ""))))
    return out


def chapter_card_png(folder, number, name, note=""):
    """A see-through 1920x1080 picture: a dark box at the bottom left with an orange edge, "CHAPTER n",
    the chapter's name and, if given, a short fact in green. Its words are kept beside it in a .txt."""
    out_dir = Path(folder) / "chapter-cards"
    out_dir.mkdir(parents=True, exist_ok=True)
    words = f"CHAPTER {number}\n{name}\n{note}"
    out = out_dir / f"{hashlib.md5((CARD_STYLE + words).encode()).hexdigest()[:12]}.png"
    out.with_suffix(".txt").write_text(words)
    if out.exists():
        return out
    lines = [(f"CHAPTER {number}", SANS, 26, "0xBEBCB0"), (name, SANS, 46, "white")]
    if note:
        lines.append((note, MONO, 32, "0x96E696"))
    width = max(len(t) * size * (0.6 if font == MONO else 0.64) for t, font, size, _ in lines) + 80
    top = 1010 - (60 + sum(size + 14 for _, _, size, _ in lines))
    texts = []
    y = top + 26
    for n, (text, font, size, colour) in enumerate(lines):
        f = out_dir / f"{out.stem}-{n}.txt"
        f.write_text(text)  # read from a file, so quotes and colons need no escaping
        texts.append(f"drawtext=fontfile={font}:textfile={f}:fontsize={size}:fontcolor={colour}:x=112:y={y}")
        y += size + 14
    height = 1010 - top
    graph = (f"[0][1]overlay=70:{top}:format=rgb[a];[a][2]overlay=70:{top}:format=rgb,format=rgba,"
             + ",".join(texts))
    lavfi = lambda source: ["-f", "lavfi", "-i", f"{source},format=rgba"]
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *lavfi("color=c=black@0.0:s=1920x1080"),
                    *lavfi(f"color=c=0x10100F@0.92:s={int(width)}x{height}"), *lavfi(f"color=c=0xD95926:s=12x{height}"),
                    "-filter_complex", graph, "-pix_fmt", "rgba", "-frames:v", "1", str(out)], check=True, capture_output=True)
    return out


def _leaf(track, at):
    return {"data": f"{TRACKS[track]}:{at}:-1", "leaf": "clip", "type": "Leaf"}


def _pair(sound, picture, at):
    """Sound and picture of the same file, linked as Kdenlive links them."""
    return {"children": [_leaf(sound, at), _leaf(picture, at)], "type": "AVSplit"}


def _position(project, entry, rect):
    project.effect(entry, "qtblend", "qtblend", {
        "rotate_center": "1", "compositing": "0", "distort": "0",
        "rect": f"{timecode(0)}={' '.join(map(str, rect))} 1.000000", "rotation": f"{timecode(0)}=0"})


def _pop(project, entry, rect, length):
    """Rise in from just below and fade in, stay, then go back down."""
    x, y, w, h = rect
    t = min(8, length // 3)
    keys = [(0, y + 60, 0), (t, y, 1), (length - 1 - t, y, 1), (length - 1, y + 60, 0)]
    project.effect(entry, "qtblend", "qtblend", {
        "rotate_center": "1", "compositing": "0", "distort": "0",
        "rect": ";".join(f"{timecode(f)}={x} {yy} {w} {h} {a:.6f}" for f, yy, a in keys),
        "rotation": f"{timecode(0)}=0"})


def _icon(project, cfg, at):
    length, fade = round(cfg.icon_seconds * FPS), round(cfg.icon_fade * FPS)
    entry = project.place("V2", cfg.icon, IMAGE, at, 0, length)
    _position(project, entry, cfg.icon_rect)
    for name, first, alpha in (("fade_from_black", 0, (0, 1)), ("fade_to_black", length - 1 - fade, (1, 0))):
        project.effect(entry, "brightness", name, {
            "start": "1", "level": "1",
            "alpha": f"{timecode(0)}={alpha[0]};{timecode(fade)}={alpha[1]}"}, first, first + fade)


def _subscribe(project, cfg, at):
    lengths = project.source(cfg.subscribe, AV)["lengths"]
    length = min(lengths["video"], lengths.get("audio", lengths["video"]))
    sound = project.place("A3", cfg.subscribe, AV, at, 0, length)
    project.effect(sound, "volume", "volume", {
        "window": "75", "max_gain": "20dB", "level": f"{timecode(0)}={cfg.subscribe_db:g}", "channel_mask": "-1"})
    entry = project.place("V2", cfg.subscribe, AV, at, 0, length)
    if see_through(cfg.subscribe):  # made with its own transparency, for the whole picture: shown as it is
        return
    project.effect(entry, "chroma", "chroma", {
        "key": f"{timecode(0)}={cfg.subscribe_green}", "variance": f"{timecode(0)}={cfg.subscribe_green_variance}"})
    _position(project, entry, cfg.subscribe_rect)


def see_through(path) -> bool:
    """Whether a video has transparency of its own (an alpha channel)."""
    video = next((s for s in probe(path)["streams"] if s["codec_type"] == "video"), {})
    fmt = video.get("pix_fmt", "")
    return fmt in ("argb", "rgba", "abgr", "bgra", "ya8", "ya16le") or fmt.startswith(("yuva", "gbrap", "rgba", "bgra"))


def _file_hash(path):
    """Kdenlive's own fingerprint: the whole file up to 2 MB, else its first and last MB."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size <= 2000000:
            return hashlib.md5(f.read()).hexdigest()
        head = f.read(1000000)
        f.seek(-1000000, os.SEEK_END)
        return hashlib.md5(head + f.read()).hexdigest()


def _set(element, name, value):
    p = element.find(f"property[@name='{name}']")
    if p is None:
        p = etree.Element("property", name=name)
        element.insert(len(element.findall("property")), p)
    p.text = str(value)


def _new(tag, properties, **attributes):
    e = etree.Element(tag, **attributes)
    for name, value in properties.items():
        etree.SubElement(e, "property", name=name).text = str(value)
    return e


class _Project:
    def __init__(self, folder):
        self.root = etree.parse(str(TEMPLATE), etree.XMLParser(remove_blank_text=True)).getroot()
        self.root.set("root", str(folder))
        byid = {e.get("id"): e for e in self.root if e.get("id")}
        self.bin = byid["main_bin"]
        self.outer = self.root.findall("tractor")[-1]
        self.sequence = byid[self.outer.find("track").get("producer")]
        black, *tracks = [byid[t.get("producer")] for t in self.sequence.findall("track")]
        self.black = black
        self.tractors = dict(zip(TRACKS, tracks))
        self.playlists = {t: [byid[x.get("producer")] for x in e.findall("track")] for t, e in self.tractors.items()}
        for pair in self.playlists.values():
            for playlist in pair:
                for child in playlist.xpath("entry|blank"):
                    playlist.remove(child)
        self.ends = dict.fromkeys(TRACKS, 0)
        self.producers = {t: {} for t in TRACKS}   # track -> (source, speed) -> producer
        self.files = {}                            # source path -> what Kdenlive's bin knows about it
        self.counter = 0

    def _id(self, kind):
        self.counter += 1
        return f"{kind}_{self.counter}"

    def source(self, path, kind):
        path = Path(path)
        if path not in self.files:
            if not path.exists():
                raise ValueError(f"file not found: {path}")
            info = {"streams": []} if kind == IMAGE else probe(path)
            lengths = {"all": 1 << 20} if kind == IMAGE else _lengths(path, info)
            index = {t: next((s["index"] for s in info["streams"] if s["codec_type"] == t), -1)
                     for t in ("audio", "video")}
            self.files[path] = {"length": lengths["all"], "lengths": lengths, "kind": kind, "index": index, "id": len(self.files) + 4,
                                "uuid": f"{{{uuid.uuid4()}}}", "size": path.stat().st_size, "hash": _file_hash(path)}
        return self.files[path]

    def _producer(self, path, kind, length=None, track=None, speed=1.0, service="avformat-novalidate"):
        f = self.source(path, kind)
        bin_info = {
            "kdenlive:folderid": "-1", "kdenlive:id": f["id"], "kdenlive:control_uuid": f["uuid"],
            "kdenlive:clip_type": kind, "kdenlive:file_size": f["size"], "kdenlive:file_hash": f["hash"]}
        if kind == IMAGE:
            return _new("producer", {
                "length": length, "eof": "pause", "resource": path, "ttl": "25", "aspect_ratio": "1",
                "seekable": "1", "format": "1", "mlt_service": "qimage",
                "kdenlive:duration": timecode(length), **bin_info},
                **{"id": self._id("producer"), "in": timecode(0), "out": timecode(length - 1)})
        streams = {"audio_index": f["index"]["audio"], "video_index": f["index"]["video"], "astream": "0"}
        if kind == AV:
            streams["vstream"] = "0"
        role = {} if track is None else {
            "set.test_audio": "1" if track.startswith("V") else "0",
            "set.test_image": "0" if track.startswith("V") else "1"}
        if speed != 1.0:
            length = int(f["length"] / speed)
            return _new("producer", {
                "length": length, "eof": "pause", "resource": f"{speed:g}:{path}", "aspect_ratio": "1", "seekable": "1",
                **streams, "warp_speed": f"{speed:g}", "warp_resource": path, "mlt_service": "timewarp",
                "warp_pitch": "0", "kdenlive:control_uuid": f["uuid"], "kdenlive:id": f["id"], **role},
                **{"id": self._id("producer"), "in": timecode(0), "out": timecode(length - 1)})
        return _new("chain", {
            "length": f["length"], "eof": "pause", "resource": path, "mlt_service": service, "seekable": "1",
            **streams, **bin_info, "mute_on_pause": "0", **role},
            id=self._id("chain"), out=timecode(f["length"] - 1))

    def place(self, track, path, kind, at, start, length, speed=1.0):
        """Put `length` frames of a file at timeline frame `at`, from source frame `start`.

        Where the file ends sooner the clip is shorter (None if nothing is left); it never starts
        elsewhere, which would put sound and picture out of step.
        """
        first, _ = warped(start, start, speed)
        if kind != IMAGE:
            lengths = self.source(path, kind)["lengths"]
            available = int(lengths.get("video" if track.startswith("V") else "audio", 0) / speed)
            length = min(length, available - first)
            if length < 1:
                return None
        playlist = self.playlists[track][0]
        if kind == IMAGE:
            key = (path, length)
            make = lambda: self._producer(path, kind, length)
        elif speed != 1.0:
            key = (path, speed, at)  # Kdenlive writes one time-stretched producer per piece
            make = lambda: self._producer(path, kind, track=track, speed=speed)
        else:
            key = (path, speed)
            make = lambda: self._producer(path, kind, track=track)
        if key not in self.producers[track]:
            self.producers[track][key] = make()
        producer = self.producers[track][key]
        if at > self.ends[track]:
            etree.SubElement(playlist, "blank", length=timecode(at - self.ends[track]))
        entry = etree.SubElement(playlist, "entry", {
            "in": timecode(first), "out": timecode(first + length - 1), "producer": producer.get("id")})
        etree.SubElement(entry, "property", name="kdenlive:id").text = str(self.files[Path(path)]["id"])
        self.ends[track] = at + length
        return entry

    def effect(self, entry, service, kdenlive_id, properties, first=None, last=None):
        e = _new("filter", {**properties, "mlt_service": service, "kdenlive_id": kdenlive_id,
                            "kdenlive:collapsed": "0"}, id=self._id("filter"))
        if first:
            e.set("in", timecode(first))
        if last is not None:
            e.set("out", timecode(last))
        entry.append(e)
        return e

    def save(self, out, total, guides, groups):
        end = timecode(total - 1)
        old, new = self.sequence.get("id"), f"{{{uuid.uuid4()}}}"
        document = str(int(time.time() * 1000))
        for e in self.root.iter():
            for name, value in e.attrib.items():
                if value == old:
                    e.set(name, new)
            if e.text and old in e.text:
                e.text = e.text.replace(old, new)
        for track, tractor in self.tractors.items():
            if self.ends[track]:
                tractor.set("out", timecode(self.ends[track] - 1))
            else:
                tractor.attrib.pop("out", None)
        self.sequence.set("out", end)
        self.outer.set("out", end)
        self.outer.find("track").set("out", end)
        self.black.set("out", timecode(total + 300 * FPS))

        _set(self.sequence, "kdenlive:duration", timecode(total))
        _set(self.sequence, "kdenlive:maxduration", total)
        _set(self.sequence, "kdenlive:sequenceproperties.position", 0)
        _set(self.sequence, "kdenlive:sequenceproperties.groups", json.dumps(groups, indent=4))
        _set(self.sequence, "kdenlive:sequenceproperties.guides", json.dumps(
            [{"comment": text, "pos": pos, "type": kind} for pos, text, kind in guides],
            indent=4, ensure_ascii=False))
        for name, value in (("documentid", document), ("sessionid", f"{{{uuid.uuid4()}}}")):
            _set(self.bin, f"kdenlive:docproperties.{name}", value)
        # the template session's window arrangement, and a storage folder that does not exist here
        for name in ("layout", "browserurl", "storagefolder"):
            for p in self.bin.xpath(f"property[@name='kdenlive:docproperties.{name}']"):
                self.bin.remove(p)

        for e in self.bin.findall("entry")[1:]:  # the first is the sequence itself
            self.bin.remove(e)
        stock = []
        for path, f in self.files.items():
            length = round(5 * FPS) if f["kind"] == IMAGE else f["length"]
            p = self._producer(path, f["kind"], length, service="avformat")
            stock.append(p)
            etree.SubElement(self.bin, "entry", {
                "in": timecode(0), "out": timecode(length - 1), "producer": p.get("id")})

        # MLT reads from the top, so: profile, black, each track's clips then track, sequence, bin, outer
        profile = self.root.find("profile")
        for e in list(self.root):
            self.root.remove(e)
        self.root.extend([profile, self.black])
        for track, tractor in self.tractors.items():
            self.root.extend([*self.producers[track].values(), *self.playlists[track], tractor])
        self.root.extend([self.sequence, *stock, self.bin, self.outer])
        etree.indent(self.root, " ")
        part = out.with_name(out.name + ".part")
        etree.ElementTree(self.root).write(str(part), xml_declaration=True, encoding="utf-8")
        os.replace(part, out)
