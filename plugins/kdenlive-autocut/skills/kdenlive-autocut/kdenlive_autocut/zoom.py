"""Zooming in on the part of the screen where something is typed, then easing back out.

Found from the screen itself: a run of change in one small spot while the rest of the screen stays still (typing a
command, a setting changing) marks a moment; the frames of that moment show where the text is. The zoom is modest
(zoom_min..zoom_max), always keeps all of the changing text in view (no zoom when it is too wide for that) and
comes at most once every zoom_gap seconds, a moment the voice points at ("look at", "type") first.
It is a keyframed Transform on the video clip, with a purple guide, so it can be changed or deleted in Kdenlive.
"""
import subprocess
from pathlib import Path

import numpy as np

from .activity import RATE, activity
from .media import work_dir
from .transcribe import read_words

W, H = 1920, 1080
SMALL = 4                 # the screen is looked at 1/SMALL the size (480x270), 4 times a second
LOOKS = 4
TILE = 6                  # ... in tiles of this many of those pixels
CHANGED = 30              # grey levels: a pixel this much different from the start of the moment has changed
LEFT_CONTEXT = 160        # pixels of the line before the typed text (the prompt) kept in view where there is room
MARGIN = 48
START_AFTER = 5.0         # no zoom in the first seconds of the video
HISTORY = 15.0            # seconds before a moment that are looked at for spots that never stop changing ...
BUSY = 0.05               # ... this share of the time or more: a system monitor or clock, left out (with its panel)
ALONE = 0.3               # a second patch of change this big (against the biggest) makes it unclear where to look
MOST_CHANGES = 4          # typed text changes a spot a few times and then stays; more and it is something moving


def moments(whole, local, cfg):
    """(start, end) seconds of a recording where one small spot keeps changing and the rest of the screen is still."""
    busy = [lo >= cfg.small_change and wh < cfg.zoom_screen_max for wh, lo in zip(whole, local)]
    runs, start, quiet = [], None, 0
    for i, b in enumerate(busy + [False] * (RATE + 1)):
        if b:
            start = i if start is None else start
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet > RATE // 2:          # a pause of more than half a second ends the run
                end = i - quiet + 1
                if (end - start) / RATE >= cfg.zoom_typing:
                    runs.append((start / RATE, end / RATE))
                start, quiet = None, 0
    return runs


def _shots(video, fps, start=None, length=None):
    w, h = W // SMALL, H // SMALL
    cut = [] if start is None else ["-ss", f"{max(start, 0):.3f}", "-t", f"{length:.3f}"]
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *cut, "-i", str(video), "-an",
           "-vf", f"fps={fps},scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8)[: len(raw) // (w * h) * w * h].reshape(-1, h, w).astype(np.int16)


def _tiles(changed):
    h, w = changed.shape[-2:]
    return changed[..., : h // TILE * TILE, : w // TILE * TILE].reshape(
        *changed.shape[:-2], h // TILE, TILE, w // TILE, TILE).sum(axis=(-3, -1)) >= 2


def _grow(mask, n):
    out = mask.copy()
    for _ in range(n):
        m = out.copy()
        m[1:] |= out[:-1]; m[:-1] |= out[1:]; m[:, 1:] |= out[:, :-1]; m[:, :-1] |= out[:, 1:]
        out = m
    return out


def _patches(mask):
    """The cells [(y, x)] of each connected patch of a mask."""
    seen, found = np.zeros_like(mask), []
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        stack, cells = [start], []
        seen[start] = True
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        found.append(cells)
    return found


def _boxes(mask):
    """Each patch of the mask filled out to its bounding box (a monitor panel has still parts too)."""
    out = np.zeros_like(mask)
    for cells in _patches(mask):
        ys, xs = zip(*cells)
        out[min(ys):max(ys) + 1, min(xs):max(xs) + 1] = True
    return out


def region(video, start, end, cfg):
    """(x, y, width) of the 16:9 part of the 1920x1080 picture to fill the screen with, or None if no modest zoom
    keeps everything that changes between start and end (seconds) in view."""
    before = min(HISTORY, max(start - 0.25, 0))
    shots = _shots(video, LOOKS, start - 0.25 - before, end - start + 0.75 + before)
    first = int(before * LOOKS)
    if len(shots) - first < 2:
        return None
    flips = _tiles(np.abs(np.diff(shots, axis=0)) > CHANGED)            # tile changed from one look to the next
    if first >= 2 * LOOKS:                                               # faint changes count here: a monitor's digits
        faint = _tiles(np.abs(shots[LOOKS:first] - shots[:first - LOOKS]) > CHANGED // 3)
        busy = _boxes(_grow(faint.mean(axis=0) >= BUSY, 2))
    else:
        busy = np.zeros(flips.shape[1:], bool)
    now = shots[first:]
    tiles = (_tiles(np.abs(now[1:] - now[0]).max(axis=0) > CHANGED) & ~busy
             & (flips[first:].sum(axis=0) <= MOST_CHANGES * max(1, (end - start) / 6)))
    # the biggest patch of change is what is typed; a stray spot elsewhere (the mouse, a clock) is not
    patches = [[c for c in cells if tiles[c]] for cells in _patches(_grow(tiles, 1))]
    patches.sort(key=len, reverse=True)
    if not patches or len(patches[0]) < 3 or (len(patches) > 1 and len(patches[1]) > len(patches[0]) * ALONE):
        return None                                      # nothing typed, or two things changing: unclear, no zoom
    best = patches[0]
    ys, xs = (np.array(v) for v in zip(*best))
    x0, x1 = xs.min() * TILE * SMALL, (xs.max() + 1) * TILE * SMALL
    y0, y1 = ys.min() * TILE * SMALL, (ys.max() + 1) * TILE * SMALL
    x0, x1, y0, y1 = x0 - MARGIN, x1 + MARGIN, y0 - MARGIN, y1 + MARGIN
    width = max(x1 - x0, (y1 - y0) * 16 / 9, W / cfg.zoom_max)
    if width > W / cfg.zoom_min:
        return None
    x0 = max(x0 - min(LEFT_CONTEXT, width - (x1 - x0)), 0)          # show the prompt before what is typed
    x = min(max((x0 + x1) / 2 - width / 2, 0), W - width) if x1 - x0 > width else min(max(x0, 0), W - width)
    height = width * 9 / 16
    y = min(max((y0 + y1) / 2 - height / 2, 0), H - height)
    return round(x), round(y), round(width)


def pieces_of(runs, cfg):
    """Long runs (a system monitor keeps changing too) looked at in parts as long as a zoom can be."""
    step = max(cfg.zoom_max_seconds - 2.0, cfg.zoom_typing)
    out = []
    for a, b in runs:
        while b - a > step + cfg.zoom_typing:
            out.append((a, a + step))
            a += step
        out.append((a, b))
    return out


def choose(found, cfg):
    """found: (start, end, cue, ...) on the timeline. The best spread out zoom_gap apart, cued and longer ones first."""
    chosen = []
    for f in sorted(found, key=lambda f: (-f[2], -(f[1] - f[0]), f[0])):
        if all(abs(f[0] - c[0]) >= cfg.zoom_gap and (f[1] <= c[0] or f[0] >= c[1]) for c in chosen):
            chosen.append(f)
    return sorted(chosen)


def plan(folder, cfg, pieces, fps):
    """Add "zooms" [(first, last frame within the clip, (x, y, width))] to pieces; returns [(timeline frame, label)]."""
    if not cfg.zoom:
        return []
    found = []
    for i, p in enumerate(pieces):
        if p.get("cover") or p.get("zoom") or p["speed"] != 1.0 or p["length"] < cfg.zoom_min_seconds * fps:
            continue
        stem = work_dir(p["capture"].path.parent) / p["capture"].path.stem
        video = stem.with_name(stem.name + "-30fps.mp4")
        act = activity(video, cfg)
        words_file = stem.with_name(stem.name + "-words.json")
        words = read_words(words_file) if words_file.exists() else []
        first, last = p["start"] / fps, p["end"] / fps
        for a, b in pieces_of(moments(act.whole, act.local, cfg), cfg):
            if b <= first or a >= last:
                continue
            a, b = max(a, first), min(b, last)
            ws, we = max(a - 0.5, first + 0.1), min(b + 1.5, last - 0.1)
            we = min(we, ws + cfg.zoom_max_seconds)
            if we - ws < cfg.zoom_min_seconds:
                continue
            at = p["at"] / fps + ws - first
            if at < START_AFTER:
                continue
            rect = region(video, a, min(b, we), cfg)
            if rect is None:
                continue
            said = " ".join(w.text.lower() for w in words if a - 3 <= w.start <= b + 1)
            cue = int(any(c in said for c in cfg.zoom_words))
            found.append((at, at + we - ws, cue, i, round((ws - first) * fps), round((we - first) * fps) - 1, rect))
    guides = []
    for at, _, cue, i, a, b, rect in choose(found, cfg):
        pieces[i].setdefault("zooms", []).append((a, b, rect))
        guides.append((pieces[i]["at"] + a, f"Zoom {W / rect[2]:.1f}x" + (" (cued by the voice)" if cue else "")))
    if guides:
        print(f"zooms on typed text: {len(guides)} (purple guides)", flush=True)
    return guides


def keyframes(a, b, rect, ease, timecode):
    """The Transform rect: full picture, eased in to the zoom, held, eased back out (frames within the clip)."""
    x, y, w = rect
    s = W / w
    zoomed = f"{round(-x * s)} {round(-y * s)} {round(W * s)} {round(H * s)} 1.000000"
    full = f"0 0 {W} {H} 1.000000"
    e = max(1, min(ease, (b - a) // 3))
    return ";".join([f"{timecode(a)}~={full}", f"{timecode(a + e)}={zoomed}",
                     f"{timecode(b - e)}~={zoomed}", f"{timecode(b)}={full}"])
