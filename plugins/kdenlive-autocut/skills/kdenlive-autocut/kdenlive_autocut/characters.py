"""Cartoon characters in place of a face cam.

The characters folder (setting `characters`) holds transparent PNGs:
  presenter-<scheme>-<pose>.png  you, in a few colour schemes (poses such as wave, idle, point, thumb)
  buddy.png                      an optional companion (a pet, say), never recoloured, shown beside you
  helper-<scheme>-<pose>.png     a small helper that pops up when you point out a possible problem
Each new video takes the next scheme of each (kept in ROTATION); a project keeps the
schemes it got in its work folder's characters.json, so rebuilding it does not change them.

Where they appear is the edit list's "characters": [{"who", "capture", "time", "pose", "note"}], with
who = presenter, buddy, presenter+buddy or helper, and time in seconds of that capture. The first build
suggests them (presenter and buddy at the start, presenter at each chapter, helper at phrases such as
"be careful") and writes them there, to be changed and built again.
"""
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from .media import probe

FILE = re.compile(r"^(presenter|helper)-([a-z0-9]+)-([a-z0-9]+)\.png$")
ROLES = ("presenter", "helper")
WHO = ("presenter", "buddy", "presenter+buddy", "helper")
# which scheme each characters folder gave last, beside the user's settings (a folder that comes with the
# skill may be replaced by an update or be read-only)
ROTATION = Path("~/.config/kdenlive-autocut/character-rotation.json").expanduser()


def schemes(folder, role) -> list[str]:
    return sorted({m[2] for p in Path(folder).iterdir() if (m := FILE.match(p.name)) and m[1] == role})


def choose_schemes(folder, work) -> dict:
    """{role: scheme} for the project in work: the one it already has, otherwise the next in rotation."""
    mine = Path(work) / "characters.json"
    if mine.exists():
        return json.loads(mine.read_text())
    every = json.loads(ROTATION.read_text()) if ROTATION.exists() else {}
    last = every.get(str(folder), {})
    chosen = {}
    for role in ROLES:
        found = schemes(folder, role)
        if found:
            i = found.index(last[role]) + 1 if last.get(role) in found else 0
            chosen[role] = found[i % len(found)]
    ROTATION.parent.mkdir(parents=True, exist_ok=True)
    ROTATION.write_text(json.dumps({**every, str(folder): {**last, **chosen}}, indent=1))
    mine.write_text(json.dumps(chosen))
    return chosen


def picture(folder, role, scheme, pose) -> Path | None:
    """The PNG for a role in a scheme and pose; another pose of the scheme if that one is missing."""
    folder = Path(folder)
    if role == "buddy":
        return folder / "buddy.png" if (folder / "buddy.png").exists() else None
    exact = folder / f"{role}-{scheme}-{pose}.png"
    if exact.exists():
        return exact
    for calm in ("idle", "wave", "plain", "up"):  # a calm pose rather than a pointing one
        if (folder / f"{role}-{scheme}-{calm}.png").exists():
            return folder / f"{role}-{scheme}-{calm}.png"
    others = sorted(folder.glob(f"{role}-{scheme}-*.png"))
    return others[0] if others else None


def suggest(segments, words, cfg) -> list[dict]:
    """Default placements, in capture time: presenter (and buddy) at the start, the presenter at each later
    chapter, the helper where a possible problem is pointed out (no closer together than helper_gap)."""
    kept = [s for s in segments if s.action != "cut"]
    if not kept:
        return []
    out = [dict(who="presenter+buddy", capture=kept[0].capture, time=round(kept[0].start, 2), pose="wave",
                note="hello")]
    for s in kept[1:]:
        if s.chapter:
            out.append(dict(who="presenter", capture=s.capture, time=round(s.start, 2), pose="point", note=s.chapter))
    phrases = [p.lower().split() for p in cfg.helper_words]
    last = {}
    for name, ws in words.items():
        plain = [re.sub(r"[^\w']", "", w.text.lower()) for w in ws]
        for i, w in enumerate(ws):
            hit = next((p for p in phrases if plain[i:i + len(p)] == p), None)
            if not hit or not any(s.capture == name and s.start <= w.start < s.end for s in kept):
                continue
            if w.start - last.get(name, -1e9) < cfg.helper_gap:
                continue
            last[name] = w.start
            out.append(dict(who="helper", capture=name, time=round(w.start, 2), pose="up", note=" ".join(hit)))
    return out


def read_characters(edl):
    """The edit list's character placements, or None when it has none yet."""
    try:
        found = json.loads(Path(edl).read_text()).get("characters")
    except (json.JSONDecodeError, AttributeError) as e:
        raise ValueError(f"{edl} is not a valid edit list: {e}") from None
    if found is None:
        return None
    for n, c in enumerate(found, 1):
        if c.get("who") not in WHO or not {"capture", "time"} <= set(c):
            raise ValueError(f"{edl}, character {n}: needs who ({', '.join(WHO)}), capture and time")
    return found


def write_characters(edl, placements):
    """Put the placements into the edit list, keeping everything else in it."""
    data = json.loads(Path(edl).read_text())
    data["characters"] = placements
    text = json.dumps(data, ensure_ascii=False)
    # keep the edit list readable: one segment or character per line
    text = re.sub(r'(\[|\}, )(\{"(capture|who)")', lambda m: m[1].rstrip() + "\n  " + m[2], text)
    Path(edl).write_text(text + "\n")


def timeline_frame(pieces, capture, seconds, fps=30):
    """Where a moment of a capture plays in the project, or None if it was cut."""
    src = round(seconds * fps)  # the same rounding as the pieces' own start frames
    for p in pieces:
        if p["capture"].path.name == capture and p["start"] <= src < p["start"] + p["length"] * p["speed"]:
            return p["at"] + int((src - p["start"]) / p["speed"])
    return None


def with_buddy(person, buddy, out) -> Path:
    """Both side by side, standing on the same line, at the sizes they were drawn (cached in out)."""
    out = Path(out)
    if out.exists() and out.stat().st_mtime >= max(Path(person).stat().st_mtime, Path(buddy).stat().st_mtime):
        return out
    h = max(_size(person)[1], _size(buddy)[1])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(person), "-i", str(buddy), "-filter_complex",
                    f"[0]format=rgba,pad=iw+40:{h}:0:oh-ih:color=0x00000000[a];"
                    f"[1]format=rgba,pad=iw:{h}:0:oh-ih:color=0x00000000[b];[a][b]hstack",
                    "-frames:v", "1", str(out)], check=True)
    return out


def _size(png):
    video = next(s for s in probe(png)["streams"] if s["codec_type"] == "video")
    return video["width"], video["height"]


def rect(png, height, side):
    """x, y, width, height on the 1920x1080 picture, standing on the bottom edge at the left or right."""
    w, h = _size(png)
    width = round(height * w / h)
    return (40 if side == "left" else 1920 - width - 40), 1080 - height - 10, width, height


def quiet_side(video, seconds, width, height) -> str:
    """The bottom corner with less on screen (fewer edges, such as text) at that moment: left or right."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(seconds, 0):.2f}", "-i", str(video),
                          "-frames:v", "1", "-vf", "scale=480:270,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    if len(raw) < 480 * 270:
        return "right"
    frame = np.frombuffer(raw[:480 * 270], np.uint8).reshape(270, 480).astype(float)
    edges = np.abs(np.diff(frame, axis=1))[:-1, :] + np.abs(np.diff(frame, axis=0))[:, :-1]
    w, h = max(1, round(width / 4) + 10), max(1, round(height / 4))
    left, right = edges[-h:, :w].mean(), edges[-h:, -w:].mean()
    return "left" if left < right else "right"
