"""Text for the YouTube upload: chapters from the project's blue guides, plus what is said in each.

The titles, description and tags are written by Claude (and the user) in <name>-youtube.md; running
`kdenlive-autocut youtube` again renews only its chapter list, from the project as it is now.
"""
import json
import re
from pathlib import Path

from lxml import etree

from .kdenlive import CHAPTER_GUIDE, FPS, layout
from .media import work_dir
from .transcribe import read_words

MIN_CHAPTER = 10  # YouTube ignores chapters shorter than this
MIN_CHAPTERS = 3  # ... and the whole list when there are fewer than this
TAG_LIMIT = 500   # characters for all tags together

TEMPLATE = """# YouTube text: {title}

Claude wrote this from what is said in the video; change anything. Running `kdenlive-autocut youtube` again
renews only the chapter list, from the project as it is then.

## Titles

1.
2.
3.

## Description

Write a short summary: what the video shows and who it is for.

What you will see:
-

Commands used in the video:

## Chapters

Paste these at the end of the description; YouTube turns them into chapters.

{chapters}

## Tags

(10 to 15 tags separated by commas, at most {limit} characters in all)
"""


def chapters(project) -> list:
    """(seconds, name) of every chapter guide in a project, including any the user added or moved."""
    root = etree.parse(str(project)).getroot()
    profile = root.find("profile")
    fps = int(profile.get("frame_rate_num")) / int(profile.get("frame_rate_den")) if profile is not None else FPS
    for tractor in root.iter("tractor"):
        found = tractor.findtext("property[@name='kdenlive:sequenceproperties.guides']")
        if found:
            return sorted((g["pos"] / fps, g["comment"]) for g in json.loads(found) if g.get("type") == CHAPTER_GUIDE)
    return []


def stamp(seconds, hours=False):
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if hours else f"{s // 60}:{s % 60:02d}"


def youtube_chapters(found, total) -> tuple:
    """(lines as YouTube wants them, warnings): first at 0:00, each at least 10 s long, at least 3."""
    hours, kept, warnings = total >= 3600, [], []
    for pos, name in sorted(found):
        name = name.strip()
        if not name:
            continue
        if not kept and pos > 0:
            warnings.append(f"The first chapter, {name!r}, was moved from {stamp(pos, hours)} to 0:00: "
                            "YouTube needs the list to start there.")
            pos = 0
        if kept and pos - kept[-1][0] < MIN_CHAPTER:
            short = kept.pop()
            warnings.append(f"{short[1]!r} at {stamp(short[0], hours)} lasts less than {MIN_CHAPTER} s, so it was "
                            f"left out and {name!r} starts there instead.")
            pos = short[0]
        kept.append((pos, name))
    if kept and total - kept[-1][0] < MIN_CHAPTER:
        warnings.append(f"{kept[-1][1]!r} is shorter than {MIN_CHAPTER} s at the end, so it was left out.")
        kept.pop()
    if len(kept) < MIN_CHAPTERS:
        warnings.append(f"YouTube shows chapters only when there are at least {MIN_CHAPTERS}; "
                        f"this project has {len(kept)}.")
    return [f"{stamp(pos, hours)} {name}" for pos, name in kept], warnings


def write_youtube(md, lines, title):
    """Write the chapter list into md, keeping everything else that is already written there."""
    md = Path(md)
    block = "\n".join(lines)
    if not md.exists():
        md.write_text(TEMPLATE.format(title=title, chapters=block, limit=TAG_LIMIT))
        return md
    text = md.read_text()
    found = re.search(r"(## Chapters\n.*?\n\n)(.*?)(?=\n## |\Z)", text, re.S)
    if not found:
        md.write_text(text.rstrip() + f"\n\n## Chapters\n\n{block}\n")
    else:
        md.write_text(text[:found.start(2)] + block + "\n" + text[found.end(2):])
    return md


def tag_problems(text) -> list:
    """What is wrong with the Tags section of the YouTube text, as YouTube counts it."""
    found = re.search(r"## Tags\n(.*?)(?=\n## |\Z)", text, re.S)
    if not found:
        return []
    body = " ".join(line for line in found.group(1).splitlines() if line.strip() and not line.startswith("("))
    tags = [t.strip() for t in body.split(",") if t.strip()]
    used = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)
    if used > TAG_LIMIT:
        return [f"The tags take {used} characters; YouTube allows {TAG_LIMIT}."]
    return []


def project_length(project) -> float:
    """Length in seconds of the project's timeline, as saved (also after changes made in Kdenlive)."""
    root = etree.parse(str(project)).getroot()
    for tractor in root.iter("tractor"):
        if tractor.find("property[@name='kdenlive:sequenceproperties.guides']") is not None:
            h, m, s = tractor.get("out").split(":")
            return int(h) * 3600 + int(m) * 60 + float(s) + 1 / FPS
    raise ValueError(f"{project} has no timeline")


def said(folder, edl, marks_at, pieces=None) -> str:
    """What is said in each chapter, from the edit list's timeline, for writing the description."""
    if pieces is None:
        pieces, _, total, _ = layout(folder, edl)
    else:
        total = pieces[-1]["at"] + pieces[-1]["length"]
    lines = []
    for p in pieces:
        words = work_dir(folder) / f"{p['capture'].path.stem}-words.json"
        if not words.exists():
            continue
        a, b = p["start"] / FPS, p["end"] / FPS
        for w in read_words(words):
            if w.kind == "word" and a <= (w.start + w.end) / 2 < b:
                lines.append((p["at"] / FPS + (w.start - a) / p["speed"], w.text))
    starts = sorted(marks_at) or [(0, "Whole video")]
    out = []
    for n, (pos, name) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else total / FPS
        text = " ".join(t for at, t in sorted(lines) if pos <= at < end)
        out.append(f"[{stamp(pos)}] {name}\n{text}\n")
    return "\n".join(out)
