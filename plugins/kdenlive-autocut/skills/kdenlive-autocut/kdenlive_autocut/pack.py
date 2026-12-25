"""The ready-to-upload pack: one folder beside the render with everything YouTube asks for.

    <name>-upload/
        video.mp4 -> the render (a link, not a copy)
        captions.srt          what is said, names spelled right (Subtitles > Upload file > With timing)
        youtube.md            titles, description, chapters, tags (Claude fills in what the code cannot know)
        said.txt              what is said, with times: for writing the description
        thumbnail-1..3.jpg    real frames with big short text, 1280x720
        thumbnails.jpg        the three side by side, to choose from
        check.txt             the before-upload check
        UPLOAD.txt            what goes where in YouTube Studio
"""
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from lxml import etree

from . import captions
from .check import _timeline, check_render, duration, format_report, mmss
from .youtube import TAG_LIMIT, chapters, youtube_chapters

THUMB = (1280, 720)
LOOK = (160, 90)        # frames are judged this small
EVERY = 4.0             # seconds between the frames judged for thumbnails
SKIP_START = 5.0
WHITE, YELLOW = "&H00FFFFFF", "&H0000D4FF"   # ASS colours are &HAABBGGRR

UPLOAD = """What goes where in YouTube Studio

1. Upload video.mp4.
2. Title: pick one from youtube.md (under 70 characters shows in full).
3. Description: copy it from youtube.md, chapters included (YouTube turns them into chapters).
4. Thumbnail: upload one of thumbnail-1/2/3.jpg (see thumbnails.jpg to compare).
5. Tags: "Show more" > Tags, paste the line from youtube.md.
6. Subtitles: Subtitles > Add language > Upload file > With timing > captions.srt.
7. End screen: Video elements > End screen > Import from video, or add elements over the last {end}.
8. Look at check.txt first: anything marked FIX is worth fixing before you publish.
"""


def end_screen_start(project, total):
    """Where the end screen clip starts, if the project ends with one (a file named like end...), else None."""
    if not project:
        return None
    clips = _timeline(etree.parse(str(project)).getroot())[0]
    found = [a for a, n, res in clips if re.search(r"end", Path(res).stem, re.I) and abs(a + n - total) < 1.5]
    return min(found) if found else None


OVERLAY = re.compile(r"subscribe|icon|character|chapter-cards|/captions/", re.I)


def overlay_spans(project):
    """(start, end) s of what is shown over the video (subscribe animation, characters, cards): a thumbnail
    taken there would show it."""
    if not project:
        return []
    clips = _timeline(etree.parse(str(project)).getroot())[0]
    return [(a, a + n) for a, n, res in clips
            if res and (Path(res).suffix.lower() in (".mov", ".webm", ".gif") or OVERLAY.search(res))]


def _frames(video, every, size=LOOK):
    """Grey frames, one every `every` seconds, as an array (n, height, width), and colour ones for colourfulness."""
    w, h = size
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-an", "-vf",
                          f"fps=1/{every},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32)


def frame_scores(frames):
    """How good each frame is as a thumbnail: much detail and colour, not too dark or bright, nothing in motion."""
    grey = frames.mean(3)
    detail = np.abs(np.diff(grey, axis=1)).mean((1, 2)) + np.abs(np.diff(grey, axis=2)).mean((1, 2))
    rg, yb = frames[..., 0] - frames[..., 1], (frames[..., 0] + frames[..., 1]) / 2 - frames[..., 2]
    colour = np.sqrt(rg.std((1, 2)) ** 2 + yb.std((1, 2)) ** 2)
    light = grey.mean((1, 2))
    fine = (light > 35) & (light < 215) & ~passing(grey)
    return np.where(fine, detail + 0.3 * colour, 0.0)


def passing(grey, apart=2):
    """Frames where something comes and goes in the bottom right corner (a subscribe button recorded with the screen,
    a notification) while the rest of the screen stays still: it differs there from the frames before and after."""
    h, w = grey.shape[1:]
    corner, rest = (slice(h * 2 // 3, None), slice(w // 2, None)), (slice(0, h * 3 // 5), slice(None))
    out = np.zeros(len(grey), bool)
    for i in range(len(grey)):
        near = [j for j in (i - apart, i + apart) if 0 <= j < len(grey)]
        if not near:
            continue
        change = lambda part: min(np.abs(grey[i][part] - grey[j][part]).mean() for j in near)
        c, r = change(corner), change(rest)
        out[i] = c > 20 and c > 4 * r + 10
    return out


def pick_frames(scores, every, count, length, stop=None):
    """Times (s) of the best frames, spread over the video: at least a sixth of it apart where possible."""
    stop = stop if stop is not None else length
    order = [i for i in np.argsort(-scores) if SKIP_START <= i * every < stop - 2 and scores[i] > 0]
    for gap in (length / (count * 2), length / (count * 4), 0):
        chosen = []
        for i in order:
            if all(abs(i * every - t) >= gap for t in chosen):
                chosen.append(i * every)
            if len(chosen) == count:
                return sorted(chosen)
    return sorted(chosen)


def ass_text(path, size, lines, font, wrap=2):
    """Write an ASS subtitle file of (start, end, style, text) lines; styles: Big, Small, Caption, End."""
    w, h = size
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: {wrap}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Big,{font},{h // 6},{WHITE},{WHITE},&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,{max(4, h // 110)},{max(2, h // 240)},2,40,40,40,1
Style: Small,{font},{h // 9},{YELLOW},{YELLOW},&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,{max(4, h // 130)},{max(2, h // 240)},2,40,40,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    t = lambda s: f"{int(s // 3600)}:{int(s // 60 % 60):02d}:{s % 60:05.2f}"
    body = "".join(f"Dialogue: 0,{t(a)},{t(b)},{style},,0,0,0,,{text}\n" for a, b, style, text in lines)
    Path(path).write_text(head + body)
    return Path(path)


def _fit(text, width, size, share=0.62):
    """A font size at which text in bold capitals fits width (a guess from the number of characters)."""
    return int(min(size, width / max(1, len(text)) / share))


def thumbnail(video, at, top, bottom, out, font):
    """One thumbnail: the frame at `at` s, a little darker and richer, top line big and white, bottom line yellow."""
    w, h = THUMB
    out = Path(out)
    lines = []
    big, small = _fit(top, w - 100, h // 6), _fit(bottom, w - 100, h // 9)
    margin = h // 14
    if bottom:
        lines.append((0, 10, "Small", rf"{{\fs{small}}}{_ass_escape(bottom)}"))
        margin += small + h // 30
    if top:
        lines.append((0, 10, "Big", rf"{{\fs{big}\pos({w // 2},{h - margin})}}{_ass_escape(top)}"))
    style = ass_text(out.with_suffix(".ass"), THUMB, lines, font)
    shade = f"drawbox=x=0:y={h // 2}:w={w}:h={h // 2}:color=black@0.35:t=fill"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={w}:{h},eq=brightness=-0.04:saturation=1.2:contrast=1.05,{shade},"
                    f"ass={_filter_path(style)}", "-q:v", "2", str(out)], check=True)
    style.unlink()
    return out


def _ass_escape(text):
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def _filter_path(path):
    """A path as an ffmpeg filter option: its special characters escaped."""
    return re.sub(r"([\\:',\[\]; ])", r"\\\1", str(path))


def contact_sheet(pictures, out):
    inputs = [x for p in pictures for x in ("-i", str(p))]
    n = len(pictures)
    graph = "".join(f"[{i}]scale=640:360,pad=660:380:10:10:white[p{i}];" for i in range(n))
    graph += "".join(f"[p{i}]" for i in range(n)) + f"hstack=inputs={n}" if n > 1 else "[p0]copy"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *inputs, "-filter_complex", graph, "-q:v", "3",
                    str(out)], check=True)
    return Path(out)


def thumb_text(title):
    """(top, bottom) for a thumbnail from a title: before and after a colon or dash, in capitals, short."""
    parts = re.split(r"\s*[:|\u2014\u2013-]\s+", title.strip(), maxsplit=1)
    top = parts[0].upper()
    bottom = parts[1].upper() if len(parts) > 1 else ""
    shorten = lambda s, n: s if len(s.split()) <= n else " ".join(s.split()[:n])
    return shorten(top, 5), shorten(bottom, 5)


def _said(words):
    out, line, start = [], [], None
    for w in words:
        if start is None:
            start = w.start
        line.append(w.text)
        if w.text[-1:] in ".?!" and len(line) > 8:
            out.append(f"[{mmss(start)}] {' '.join(line)}")
            line, start = [], None
    if line:
        out.append(f"[{mmss(start)}] {' '.join(line)}")
    return "\n".join(out) + "\n"


TEMPLATE = """# YouTube text: {name}

Claude fills in the titles, description and tags from said.txt; change anything.

## Titles

1.
2.
3.

## Description

{description}

## Chapters

{chapters}

## Tags

(10 to 15 tags separated by commas, at most {limit} characters in all)
"""


def youtube_text(name, text_from, chapter_lines):
    """youtube.md: the user's own text (if given) with its chapters renewed, else a template to fill in."""
    listing = "\n".join(chapter_lines) or "(no chapters: add blue chapter guides in Kdenlive, or leave them out)"
    if text_from and Path(text_from).exists():
        text = Path(text_from).read_text()
        if chapter_lines:
            pattern = re.compile(r"^(?:\d+:)?\d+:\d\d .*\n?(?:(?:\d+:)?\d+:\d\d .*\n?)*", re.M)
            if pattern.search(text):
                text = pattern.sub(listing + "\n", text, count=1)
            else:
                text = text.rstrip() + "\n\n## Chapters\n\n" + listing + "\n"
        return text
    return TEMPLATE.format(name=name, description="Write a short summary: what the video shows and who it is for.",
                           chapters=listing, limit=TAG_LIMIT)


def make_pack(video, cfg, project=None, text_from=None, title=None, thumbs=None, out=None, ocr=True):
    """Make the pack; returns (folder, notes for the user)."""
    video = Path(video).absolute()
    name = video.stem.removeprefix("Ren-").removeprefix("ren-")
    if project is None:
        guess = [video.with_name(f"{name}.kdenlive"), video.with_suffix(".kdenlive")]
        project = next((p for p in guess if p.exists()), None)
    folder = Path(out) if out else video.with_name(f"{name}-upload")
    folder.mkdir(parents=True, exist_ok=True)
    work = folder / ".work"
    work.mkdir(exist_ok=True)
    notes = []
    link = folder / f"video{video.suffix}"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(video)

    length = duration(video)
    end_at = end_screen_start(project, length) if project else None
    if project and end_at is None:
        notes.append("the project does not end with an end screen clip: set end_screen in your settings and build "
                     "again, or add it in Kdenlive (YouTube's end screen needs 5-20 s at the end)")

    words = captions.fix_names(captions.spoken(captions.render_words(video, cfg), cfg.fillers),
                               cfg.names, cfg.sounds_like)
    found = captions.cues(words, cfg.caption_chars, cfg.caption_lines, cfg.caption_max_seconds)
    if end_at is not None:  # words over the end screen are its music or the cartoon, not the talk
        found = [c for c in found if c[0] < end_at]
    (folder / "captions.srt").write_text(captions.srt(found))
    (folder / "said.txt").write_text(_said([w for w in words if end_at is None or w.start < end_at]))

    chapter_lines, warnings = youtube_chapters(chapters(project), length) if project else ([], [])
    notes += warnings
    md = folder / "youtube.md"
    if md.exists():
        shutil.copy(md, work / "youtube-before.md")
        text_from = text_from or work / "youtube-before.md"
    md.write_text(youtube_text(name, text_from, chapter_lines))

    if not title:
        m = re.search(r"^## Titles?\s*\n+(?:\d+\.\s*)?(.+)$", md.read_text(), re.M)
        title = m.group(1).strip() if m and m.group(1).strip() not in ("", "1.") else name.replace("-", " ")
    top, bottom = thumbs if thumbs else thumb_text(title)
    scores = frame_scores(_frames(video, EVERY))
    for a, b in overlay_spans(project):
        scores[int(a // EVERY):int(b // EVERY) + 2] = 0
    times = pick_frames(scores, EVERY, cfg.thumbnails, length, end_at)
    pictures = [thumbnail(video, t, top, bottom, folder / f"thumbnail-{n}.jpg", cfg.font)
                for n, t in enumerate(times, 1)]
    if pictures:
        contact_sheet(pictures, folder / "thumbnails.jpg")

    if not any(work.iterdir()):
        work.rmdir()
    report = format_report(check_render(video, cfg, project, ocr=ocr))
    (folder / "check.txt").write_text(report + "\n")
    end = f"{length - end_at:.0f} s" if end_at is not None else "5-20 s"
    (folder / "UPLOAD.txt").write_text(UPLOAD.format(end=end))
    return folder, notes, times, report
