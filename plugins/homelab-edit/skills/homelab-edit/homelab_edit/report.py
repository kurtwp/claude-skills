"""A plain-language summary of what the edit list does."""
from pathlib import Path

from .cuts import read_edl
from .kdenlive import FPS, arranged, complete, layout
from .media import discover, work_dir
from .transcribe import read_words
from .youtube import stamp


def mmss(seconds):
    seconds = int(seconds + 0.5)
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def report(folder, edl=None, lean=False) -> str:
    """What the edit list does; lean keeps it to a few lines."""
    folder = Path(folder)
    captures = discover(folder)
    edl = Path(edl) if edl else work_dir(folder) / "edl.json"
    segments = read_edl(edl)
    pieces, guides, total, marks = layout(folder, edl)
    before = sum(c.duration for c in captures)
    lines = [f"Total: {mmss(before)} -> {mmss(total / FPS)} ({mmss(before - total / FPS)} shorter)"]
    if lean:
        return "\n".join(lines + _lean(pieces, guides, marks))
    for cap in arranged(captures, segments):
        mine = [p for p in pieces if p["capture"].path == cap.path and not p["hook"]]
        new = sum(p["length"] for p in mine) / FPS
        lines += ["", f"{cap.order}. {cap.path.name}: {mmss(cap.duration)} -> {mmss(new) if mine else 'left out'}"]
        cuts = {}
        for s in complete(segments, cap):
            if s.action == "cut":
                cuts.setdefault(s.reason or "other", []).append(s.end - s.start)
        if cuts:
            lines.append("   cut: " + ", ".join(
                f"{reason} x{len(t)} ({sum(t):.1f} s)" for reason, t in sorted(cuts.items(), key=lambda c: -len(c[1]))))
        for p in mine:
            if p["speed"] != 1:
                long = (p["end"] - p["start"]) / FPS
                lines.append(f"   sped up: {mmss(p['start'] / FPS)} at {p['speed']:g}x ({mmss(long)} becomes "
                             f"{mmss(p['length'] / FPS)}), at {mmss(p['at'] / FPS)} in the project")
    hook = sum(p["length"] for p in pieces if p["hook"])
    if hook:
        lines += ["", f"Hook: {hook / FPS:.1f} s at the start, then the video from the beginning"]
    if marks["chapters"]:
        lines += ["", "Chapters (blue guides):"]
        lines += [f"   {stamp(pos / FPS)}  {name}" for pos, name in sorted(marks["chapters"].items())]
    if marks["subscribe"] is not None:
        lines += ["", f"Subscribe animation at {mmss(marks['subscribe'] / FPS)}, where the edit list marks it"]
    checks = [(pos, text) for pos, (text, _) in sorted(guides.items()) if "Check: " in text]
    lines.append("")
    if not checks:
        return "\n".join(lines + ["No places are marked for checking."])
    lines.append("Check these places in the project (red guides):")
    for pos, text in checks:
        reasons = [t.removeprefix("Check: ") for t in text.split(" | ") if t.startswith("Check: ")]
        lines.append(f"   {mmss(pos / FPS)}  {', '.join(reasons)}")
    return "\n".join(lines)


def _lean(pieces, guides, marks):
    extra = []
    if marks["chapters"]:
        extra.append(f"Chapters: {len(marks['chapters'])}")
    hook = sum(p["length"] for p in pieces if p["hook"])
    if hook:
        extra.append(f"hook {hook / FPS:.0f} s")
    if marks["subscribe"] is not None:
        extra.append(f"subscribe at {mmss(marks['subscribe'] / FPS)}")
    checks = [f"{mmss(pos / FPS)} " + ", ".join(t.removeprefix("Check: ") for t in text.split(" | ") if t.startswith("Check: "))
              for pos, (text, _) in sorted(guides.items()) if "Check: " in text]
    out = [", ".join(extra)] if extra else []
    if not checks:
        return out + ["Nothing to check."]
    shown = "; ".join(checks[:8]) + (f"; and {len(checks) - 8} more" if len(checks) > 8 else "")
    return out + [f"{len(checks)} place{'s' if len(checks) > 1 else ''} to check: {shown}"]


DOUBTFUL = ("repeated take", "sound without words", "noise inside a word", "missing from the edit list")


def review(folder, edl=None, context=6) -> str:
    """Only what needs a decision: flagged or doubtful segments, with the words in them [in brackets] and a few
    words either side, then the chapter outline. Much less to read than the edit list and transcripts."""
    folder = Path(folder)
    edl = Path(edl) if edl else work_dir(folder) / "edl.json"
    segments = read_edl(edl)
    captures = arranged(discover(folder), segments)
    lines = []
    for cap in captures:
        path = work_dir(folder) / f"{cap.path.stem}-words.json"
        words = [w for w in read_words(path) if w.kind != "filler"] if path.exists() else []
        for s in complete(segments, cap):
            if not (s.flag or any(s.reason.startswith(d) for d in DOUBTFUL)):
                continue
            inside = [i for i, w in enumerate(words) if s.start <= (w.start + w.end) / 2 < s.end]
            if inside:
                a, b = inside[0], inside[-1] + 1
            else:
                a = b = next((i for i, w in enumerate(words) if w.start >= s.end), len(words))
            said = " ".join([*(w.text for w in words[max(0, a - context):a]), "[" + _clip([w.text for w in words[a:b]]) + "]",
                             *(w.text for w in words[b:b + context])])
            lines.append(f"{cap.order}. {mmss(s.start)} {s.start:.1f}-{s.end:.1f} {s.action}, {s.reason or 'flagged'}: {said}")
    out = [f"To decide ({len(lines)}):", *(f"   {line}" for line in lines)] if lines else ["Nothing to decide."]
    chapters = layout(folder, edl)[3]["chapters"]
    if chapters:
        out += ["", "Chapters: " + "; ".join(f"{stamp(pos / FPS)} {name}" for pos, name in sorted(chapters.items()))]
    return "\n".join(out)


def _clip(texts, most=14):
    """A long run of words, shortened in the middle."""
    return " ".join(texts) if len(texts) <= most else " ".join(texts[:10] + ["…"] + texts[-4:])
