"""Vertical Shorts from the finished video: two or three strong moments, 1080x1920, big captions.

`kdenlive-autocut vertical VIDEO` proposes the moments in <name>-shorts/shorts.json and renders them. Claude (or
the user) can change that list (start, end, title, crop) and run it again: an existing list is used as it is.

Each Short: the busy part of the screen (where things change, so terminal text stays readable) in a square in the
middle, the title above, the words below in big letters, two or three at a time, and at the end a card that sends
viewers to the full video.
"""
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import captions
from .check import duration, mmss
from .pack import _ass_escape, _filter_path, _fit, ass_text, end_screen_start

W, H = 1080, 1920
SQUARE_TOP = 430          # where the picture square starts
CHUNK_CHARS = 16          # a caption shows this many characters at most ...
CHUNK_WORDS = 3           # ... and this many words
SENTENCE_PAUSE = 1.0
DEAD_AIR = 4.0            # a pause this long inside a moment counts against it
APART = 30.0              # seconds between moments at least


def sentences(words):
    """[[Word]] split at the end of a sentence or a long pause."""
    out, cur = [], []
    for w in words:
        if cur and w.start - cur[-1].end > SENTENCE_PAUSE:
            out.append(cur)
            cur = []
        cur.append(w)
        if w.text[-1:] in ".?!":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _hits(text, cues):
    text = text.lower()
    return sum(text.count(c) for c in cues)


def score(words, cues):
    """How likely a run of words is to make a good Short: cue words, numbers, a question, few long pauses."""
    text = " ".join(w.text for w in words)
    gaps = sum(1 for a, b in zip(words, words[1:]) if b.start - a.end > DEAD_AIR)
    numbers = len(re.findall(r"\d+(?:\.\d+)?\s*%?|percent", text))
    pace = len(words) / max(1.0, words[-1].end - words[0].start)
    return 3 * _hits(text, cues) + numbers + text.count("?") + 0.5 * pace - 2 * gaps


def title_of(group, cues):
    """The sentence with the most cue words (else the first), cut to seven words."""
    best = max(group, key=lambda s: (_hits(" ".join(w.text for w in s), cues), -s[0].start))
    words = " ".join(w.text for w in best).split()
    text = " ".join(words[:7]).rstrip(",;:")
    return text + ("..." if len(words) > 7 else "")


def propose(words, cfg, stop=None):
    """[{start, end, title, why}] of the best moments, at most cfg.vertical_count, not overlapping."""
    cues = [c.lower() for c in cfg.vertical_words]
    found = sentences([w for w in words if stop is None or w.end <= stop])
    options = []
    for i in range(len(found)):
        for j in range(i, len(found)):
            start, end = found[i][0].start, found[j][-1].end
            if end - start > cfg.vertical_max:
                break
            if end - start >= cfg.vertical_min:
                run = [w for s in found[i:j + 1] for w in s]
                options.append((score(run, cues), start, end, found[i:j + 1]))
    chosen = []
    for s, start, end, group in sorted(options, key=lambda o: (-o[0], o[1])):
        if all(end + APART <= c["start"] or start >= c["end"] + APART for c in chosen):
            text = " ".join(w.text for g in group for w in g).lower()
            why = [c for c in cues if c in text][:4]
            chosen.append({"start": round(max(0.0, start - 0.2), 2), "end": round(end + 0.4, 2),
                           "title": title_of(group, cues),
                           "why": ("says " + ", ".join(f'"{c}"' for c in why)) if why else "steady talk, no long pauses"})
        if len(chosen) == cfg.vertical_count:
            break
    return sorted(chosen, key=lambda c: c["start"])


EDGE = 40          # brightness step that counts as an edge (text, lines, borders), on a 480x270 picture
TILE = 10          # pixels of that picture per tile
DENSE = 0.06       # share of edge pixels that makes a tile hold something
OFTEN = 0.3        # ... in this share of the frames


def _biggest_patch(grid):
    """The tiles of the biggest group of touching (or one apart) True tiles, as (rows, cols)."""
    h, w = grid.shape
    grown = grid.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            grown[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] |= \
                grid[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    seen = np.zeros_like(grown)
    best = []
    for start in zip(*np.nonzero(grown)):
        if seen[start]:
            continue
        patch, todo = [], [start]
        seen[start] = True
        while todo:
            y, x = todo.pop()
            patch.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < h and 0 <= nx < w and grown[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    todo.append((ny, nx))
        if len(patch) > len(best):
            best = patch
    return [(y, x) for y, x in best if grid[y, x]]


def content_box(video, start, end):
    """(left, top, right, bottom) on the 1920x1080 picture of what holds text or drawing most of the time
    between start and end (s): a terminal window, a chart, a form. None if nothing stands out."""
    w, h = 480, 270
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}",
                          "-i", str(video), "-an", "-vf", f"fps=1/2,scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    f = np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.int16)
    if not len(f):
        return None
    edges = (np.abs(np.diff(f, axis=2))[:, :-1, :] > EDGE) | (np.abs(np.diff(f, axis=1))[:, :, :-1] > EDGE)
    rows, cols = (h - 1) // TILE, (w - 1) // TILE
    tiles = edges[:, :rows * TILE, :cols * TILE].reshape(len(f), rows, TILE, cols, TILE).mean((2, 4))
    grid = (tiles > DENSE).mean(0) >= OFTEN
    patch = _biggest_patch(grid)
    if len(patch) < 6:
        return None
    ys, xs = [p[0] for p in patch], [p[1] for p in patch]
    k = 1920 / w
    return (int(min(xs) * TILE * k), int(min(ys) * TILE * k), int((max(xs) + 1) * TILE * k),
            int((max(ys) + 1) * TILE * k))


def crop_for(video, start, end, cfg=None, margin=40):
    """[x, y, width, height] of the 1920x1080 picture to show in the Short: what holds text or drawing, in a square
    of 1080 (shown at full size) when it fits, else as wide as it is (shown smaller). None: the middle 4:3."""
    box = content_box(video, start, end)
    if box is None:
        return None
    left, top, right, bottom = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    width, height = right - left, bottom - top
    side = 1080
    if width <= side and height <= side:
        x = int(min(max((left + right) / 2 - side / 2, 0), 1920 - side))
        return [x, 0, side, side]
    size = max(width, height)  # a square around it, so it is shown as large as the space allows
    size = min(size, 1920)
    x = int(min(max((left + right) / 2 - size / 2, 0), 1920 - size))
    y = int(min(max((top + bottom) / 2 - size / 2, 0), max(0, 1080 - size)))
    return [x, y, size, min(size, 1080)]


def chunks(words, start, end):
    """[(from, to, text)] in seconds from start: a few words at a time, for big captions."""
    out, cur = [], []
    for w in words:
        if w.end <= start or w.start >= end:
            continue
        if cur and (len(cur) >= CHUNK_WORDS or len(" ".join(x.text for x in cur + [w])) > CHUNK_CHARS
                    or cur[-1].text[-1:] in ".?!," or w.start - cur[-1].end > 0.6):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    timed = []
    for n, c in enumerate(out):
        a = max(0.0, c[0].start - start)
        nxt = out[n + 1][0].start - start if n + 1 < len(out) else end - start
        timed.append((a, min(max(c[-1].end - start + 0.3, a + 0.5), nxt), " ".join(x.text for x in c)))
    return timed


def _style_lines(title, timed, length, cfg, font):
    end_at = max(0.0, length - cfg.vertical_end_seconds)
    lines = [(0, end_at, "Title", _ass_escape(title.upper()))]
    lines += [(a, min(b, end_at), "Words", _ass_escape(t.upper().rstrip(".,;:"))) for a, b, t in timed if a < end_at]
    box = rf"{{\p1\pos(0,0)\1c&H000000&\1a&H50&\bord0\shad0}}m 0 0 l {W} 0 {W} {H} 0 {H}"
    lines += [(end_at, length, "Box", box),
              (end_at, length, "End", rf"{{\fs{_fit(cfg.vertical_end_text, W - 160, 96)}}}"
                                      + _ass_escape(cfg.vertical_end_text.upper())),
              (end_at, length, "EndSmall", _ass_escape(title))]
    return lines


def vertical_ass(path, title, timed, length, cfg):
    """The Short's words as an ASS file (title, captions, end card)."""
    ass_text(path, (W, H), _style_lines(title, timed, length, cfg, cfg.font), cfg.font, wrap=0)
    text = Path(path).read_text()
    styles = (f"Style: Title,{cfg.font},70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,5,2,8,60,60,150,1\n"
              f"Style: Words,{cfg.font},92,&H0000E5FF,&H0000E5FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,7,3,2,50,50,230,1\n"
              f"Style: Box,{cfg.font},20,&H00000000,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n"
              f"Style: End,{cfg.font},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1\n"
              f"Style: EndSmall,{cfg.font},56,&H0000E5FF,&H0000E5FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,4,2,2,60,60,560,1\n")
    Path(path).write_text(text.replace("\n[Events]", styles + "\n[Events]", 1))
    return Path(path)


def render(video, item, words, cfg, out):
    """One Short as an MP4."""
    start, end = float(item["start"]), float(item["end"])
    length = end - start
    style = vertical_ass(Path(out).with_suffix(".ass"), item["title"], chunks(words, start, end), length, cfg)
    crop = item.get("crop")
    if crop and len(crop) == 3:  # [x, y, side]: a square
        crop = [*crop, crop[2]]
    if crop:
        x, y, cw, ch = crop
        scale = min(W / cw, W / ch)
        sw, sh = round(cw * scale / 2) * 2, round(ch * scale / 2) * 2
        front = f"[0:v]crop={cw}:{ch}:{x}:{y},scale={sw}:{sh}[f]"
        place = f"overlay={(W - sw) // 2}:{SQUARE_TOP + (W - sh) // 2}"
    else:  # the middle 4:3 of the picture: smaller, but nothing at the sides is likely to matter
        h = W * 3 // 4
        front = f"[0:v]crop=1440:1080:240:0,scale={W}:{h}[f]"
        place = f"overlay=0:{SQUARE_TOP + (W - h) // 2}"
    graph = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,"
             f"eq=brightness=-0.3[b];{front};[b][f]{place},ass={_filter_path(style)},format=yuv420p[v];"
             f"[0:a]afade=t=in:d=0.15,afade=t=out:st={max(0, length - 0.5):.2f}:d=0.5[a]")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}",
                    "-i", str(video), "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                    "-crf", "20", "-preset", "medium", "-r", "30", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", str(out)], check=True)
    style.unlink()
    return Path(out)


def plan_text(items):
    return "\n".join(f"Short {n}: {mmss(i['start'])}-{mmss(i['end'])} ({i['end'] - i['start']:.0f} s) "
                     f"\"{i['title']}\"  crop {i.get('crop') or 'whole picture'}  ({i.get('why', '')})"
                     for n, i in enumerate(items, 1))


def make_shorts(video, cfg, project=None, out=None, plan_only=False):
    """Propose (or read) the moments and render them; returns (folder, items)."""
    video = Path(video).absolute()
    name = video.stem.removeprefix("Ren-").removeprefix("ren-")
    folder = Path(out) if out else video.with_name(f"{name}-shorts")
    folder.mkdir(parents=True, exist_ok=True)
    words = captions.fix_names(captions.spoken(captions.render_words(video, cfg), cfg.fillers),
                               cfg.names, cfg.sounds_like)
    listing = folder / "shorts.json"
    if listing.exists():
        items = json.loads(listing.read_text())["shorts"]
    else:
        if project is None:
            guess = video.with_name(f"{name}.kdenlive")
            project = guess if guess.exists() else None
        stop = end_screen_start(project, duration(video)) if project else None
        items = propose(words, cfg, stop)
        for item in items:
            item["crop"] = crop_for(video, item["start"], item["end"], cfg)
        listing.write_text(json.dumps({"shorts": items}, indent=1) + "\n")
    if not plan_only:
        for n, item in enumerate(items, 1):
            render(video, item, words, cfg, folder / f"short-{n}.mp4")
    return folder, items
