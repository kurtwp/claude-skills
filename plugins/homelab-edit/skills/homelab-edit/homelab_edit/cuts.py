"""Default edit decisions from the transcript and screen activity."""
import json
import math
import re
from dataclasses import asdict
from pathlib import Path

from .activity import RATE
from .types import Segment

ACTIONS = ("keep", "cut", "speed")
TOUCHING = 0.015
NOISE = "noise inside a word"
SHORTEST = 0.07  # two frames; anything shorter is not worth a cut


def propose(words, act, duration, cfg, capture="", unheard=()) -> list[Segment]:
    words = _tidy(words, duration)
    retake = _earlier_takes(words, cfg)
    spoken = [w for i, w in enumerate(words) if w.kind == "word" and i not in retake]
    if not any(w.kind == "word" for w in words):
        # Never cut what we could not hear; just get through it faster.
        long = duration > cfg.wait_min
        return [Segment(capture, 0, duration, "speed" if long else "keep",
                        cfg.active_speed if long else 1.0, "no speech found", True)]

    removed = [(w.start, w.end, "repeated take" if i in retake else NOISE if w.kind == "noise" else "filler")
               for i, w in enumerate(words) if i in retake or w.kind != "word"]
    edges = [(None, 0.0)] + [(w.start, w.end) for w in spoken] + [(duration, None)]
    changes = []
    for (_, a), (b, _) in zip(edges, edges[1:]):
        if b > a:
            items = [r for r in removed if a <= r[0] < b]
            changes += _gap(a, b, items, act, duration, cfg)
    changes = [(s, e, action, speed, "sound without words", True)
               if reason != "repeated take" and action != "keep" and any(a < e and b > s for a, b in unheard)
               else (s, e, action, speed, reason, flag)
               for s, e, action, speed, reason, flag in changes]
    return _fill(changes, duration, capture)


def _tidy(words, duration):
    """Sort, and stop words overlapping each other or running past the end."""
    out, last = [], 0.0
    for w in sorted(words, key=lambda w: w.start):
        start, end = max(w.start, last), min(w.end, duration)
        if end > start:
            out.append(type(w)(w.text, start, end, w.kind))
            last = end
    return out


def _earlier_takes(words, cfg):
    """Indexes of words in sentences that are started again shortly afterwards."""
    sentences, current = [], []
    previous = None
    for i, w in enumerate(words):
        if w.kind != "word":
            continue
        if current and (previous.text[-1:] in ".?!" or w.start - previous.end > cfg.silence_min):
            sentences.append(current)
            current = []
        current.append(i)
        previous = w
    sentences.append(current)

    def opening(sentence):
        return [re.sub(r"[^\w]", "", words[i].text.lower()) for i in sentence[:cfg.repeat_words]]

    cut = set()
    for n, early in enumerate(sentences):
        if len(early) < cfg.repeat_words:
            continue
        for late in sentences[n + 1:]:
            if words[late[0]].start - words[early[0]].start > cfg.repeat_window:
                break
            if opening(late) == opening(early):
                cut.update(early)
                break
    return cut


def _is_still(act, start, end, cfg):
    """True when nothing moved between start and end; a small change counts too (a progress counter).

    Sample i covers (i-1)/RATE .. i/RATE.
    """
    first, last = math.floor(start * RATE) + 1, math.ceil(end * RATE)
    if last > len(act.whole) + 1:
        return False  # nothing was measured there, so do not assume
    if max(act.whole[first:last + 1], default=0.0) >= cfg.still_threshold:
        return False
    return max(act.local[first:last + 1], default=0.0) < cfg.small_change


def _wait_speed(seconds, cfg):
    """A whole number (easy to read in Kdenlive) that keeps a long wait from dragging on."""
    return float(min(cfg.max_speed, max(cfg.active_speed, math.ceil(round(seconds / cfg.wait_plays, 3)))))


def _gap(a, b, items, act, duration, cfg):
    """Changes for the stretch between two kept words, as (start, end, action, speed, reason, flag)."""
    half = cfg.silence_keep / 2

    def silence(start, end, trim_start, trim_end):
        """What to do with a quiet stretch; trims are what stays next to a kept word."""
        s, e = start + trim_start, end - trim_end
        if end - start <= cfg.silence_min or e - s < SHORTEST:
            return None
        if end - start <= cfg.wait_min or _is_still(act, s, e, cfg):
            return (s, e, "cut", 1.0, "silence", False)
        return (s, e, "speed", _wait_speed(e - s, cfg), "wait", False)

    if not items:
        found = silence(a, b, half if a > 0 else 0, half if b < duration else 0)
        return [found] if found else []

    # Cut everything from the first to the last removed word, except waits.
    lead, trail = items[0][0] - a, b - items[-1][1]
    start = a + (0 if a == 0 else min(cfg.pad, lead) if lead <= cfg.silence_min else half)
    end = b - (0 if b == duration else min(cfg.pad, trail) if trail <= cfg.silence_min else half)
    # the removed word runs straight into a kept one, so a syllable may be lost or left over
    tight = (a > 0 and lead < TOUCHING) or (b < duration and trail < TOUCHING)
    marks = [a] + [t for s, e, _ in items for t in (s, e)] + [b]
    busy = []
    for s, e in zip(marks[::2], marks[1::2]):
        found = silence(s, e, start - s if s == a else 0, e - end if e == b else 0)
        if found and found[2] != "cut":
            busy.append(found)

    out, at = [], start
    for stop, resume, pause in [(p[0], p[1], p) for p in busy] + [(end, end, None)]:
        inside = [i for i in items if i[0] < stop and i[1] > at]
        if stop - at >= SHORTEST and inside:
            retake = any(i[2] == "repeated take" for i in inside)
            lost = sum(i[1] - i[0] for i in inside)
            noise = any(i[2] == NOISE for i in inside)
            out.append((at, stop, "cut", 1.0, "repeated take" if retake else NOISE if noise else "filler",
                        retake or noise or tight or lost > cfg.flag_speech_over))
        if pause:
            out.append(pause)
        at = resume
    return out


def _fill(changes, duration, capture):
    """Put "keep" segments between the changes so the whole capture is covered."""
    segs, at = [], 0.0
    for start, end, action, speed, reason, flag in changes:
        if start > at:
            segs.append(Segment(capture, at, start))
        segs.append(Segment(capture, start, end, action, speed, reason, flag))
        at = end
    if at < duration:
        segs.append(Segment(capture, at, duration))
    return segs


def write_edl(path, segments):
    lines = []
    for s in segments:
        d = asdict(s)
        d["start"], d["end"] = round(s.start, 3), round(s.end, 3)
        for field in ("chapter", "subscribe"):
            if not d[field]:
                del d[field]
        lines.append("  " + json.dumps(d, ensure_ascii=False))
    Path(path).write_text('{"segments": [\n' + ",\n".join(lines) + "\n]}\n")


def read_edl(path) -> list[Segment]:
    return _read(path, "segments", "segment")


def read_hook(path) -> list[Segment]:
    """The cold open: pieces played once at the very start, before the video proper."""
    return _read(path, "hook", "hook", required=False)


def read_notes(path) -> dict:
    """{chapter name: a short fact for its chapter card}, from the edit list's "chapter_notes"."""
    try:
        notes = json.loads(Path(path).read_text()).get("chapter_notes", {})
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, AttributeError) as e:
        raise ValueError(f"{path} is not a valid edit list: {e}") from None
    if not isinstance(notes, dict):
        raise ValueError(f'{path}: "chapter_notes" must map chapter names to a short text')
    return {str(k): str(v) for k, v in notes.items()}


def read_order(path) -> str:
    """"as listed" to play the segments in list order; otherwise each recording plays whole where first named."""
    try:
        order = json.loads(Path(path).read_text()).get("order", "first mention")
    except (json.JSONDecodeError, AttributeError) as e:
        raise ValueError(f"{path} is not a valid edit list: {e}") from None
    if order not in ("as listed", "first mention"):
        raise ValueError(f'{path}: "order" must be "as listed" or "first mention", not {order!r}')
    return order


def read_cover(path) -> list:
    """Pictures shown instead of the video over parts of a recording (a frozen screen capture, say):
    [{"capture", "start", "end", "picture"}]; the voice goes on as usual. A relative picture path is
    taken from the recordings' folder."""
    try:
        found = json.loads(Path(path).read_text()).get("cover", [])
    except (json.JSONDecodeError, AttributeError) as e:
        raise ValueError(f"{path} is not a valid edit list: {e}") from None
    folder = Path(path).absolute().parent.parent
    covers = []
    for n, d in enumerate(found, 1):
        where = f"{path}, cover {n}"
        if not {"capture", "start", "end", "picture"} <= set(d):
            raise ValueError(f"{where}: needs capture, start, end and picture")
        picture = folder / Path(d["picture"]).expanduser()
        if not picture.is_file():
            raise ValueError(f"{where}: {picture} does not exist")
        if not 0 <= d["start"] < d["end"]:
            raise ValueError(f"{where}: end must be after start")
        covers.append({"capture": d["capture"], "start": d["start"], "end": d["end"], "picture": picture})
    return covers


def _read(path, key, name, required=True):
    try:
        data = json.loads(Path(path).read_text())
        found = data[key] if required else data.get(key, [])
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"{path} is not a valid edit list: {e}") from None
    segments = []
    for n, d in enumerate(found, 1):
        try:
            s = Segment(**d)
        except TypeError as e:  # a missing or unknown field; the message names it
            raise ValueError(f"{path}, {name} {n}: {str(e).replace('Segment.__init__() ', '')}") from None
        for field in ("start", "end", "speed"):
            if not isinstance(getattr(s, field), (int, float)):
                raise ValueError(f"{path}, {name} {n}: {field} must be a number, not {getattr(s, field)!r}")
        where = f"{path}, {name} {n} ({s.capture} at {s.start} s)"
        if s.action not in ACTIONS:
            raise ValueError(f"{where}: action must be one of {', '.join(ACTIONS)}, not {s.action!r}")
        if not 0 <= s.start < s.end:
            raise ValueError(f"{where}: end must be after start")
        if s.action == "speed" and s.speed <= 0:
            raise ValueError(f"{where}: speed must be above 0")
        segments.append(s)
    return segments
