"""Captions for the finished video: a .srt from what is said in the render, with names spelled right.

The render's sound is transcribed (on the GPU server when one is set), so the captions follow the video as it
was really exported, whatever was changed by hand in Kdenlive. Ums and stutters are left out, and the names in
the settings' word list are spelled as written there (Ollama, nvidia-smi, ...).
"""
import difflib
import re
import subprocess
from pathlib import Path

from .media import is_fresh
from .transcribe import transcribe
from .types import Word

PAUSE = 0.7      # a pause this long starts a new caption
SHORTEST = 1.0   # seconds a caption stays at least
LINGER = 0.3     # seconds it stays after the last word, if nothing follows
CLOSE = 0.85     # how alike a heard word and a name must be to take the name (and same first letter)


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _split_end(text):
    """(word, punctuation after it, possessive 's)."""
    m = re.match(r"^(.*?)('s)?([.,!?;:]*)$", text, re.S)
    return m.group(1), m.group(3), m.group(2) or ""


def fix_names(words, names, sounds_like=None):
    """Words with the names spelled right: a run of up to four words that sounds like a name becomes the name.

    names: how to write them ("nvidia-smi"); "nvidia smi" heard as two words is matched too.
    sounds_like: {"what is heard": "what to write"} for what the transcriber gets wrong ("olama": "Ollama").
    """
    targets = {_norm(n): n for n in names if _norm(n)}
    targets.update({_norm(k): v for k, v in (sounds_like or {}).items() if _norm(k)})
    longest = max([len(k.split()) for k in (sounds_like or {})] + [len(re.split(r"[\s-]+", n)) for n in names] + [1])
    long_names = [n for n in names if len(_norm(n)) >= 5]
    out, i = [], 0
    while i < len(words):
        for n in range(min(longest, 4, len(words) - i), 0, -1):
            chunk = words[i:i + n]
            core, punct, owner = _split_end(chunk[-1].text)
            key = "".join(_norm(w.text) for w in chunk[:-1]) + _norm(core)
            if key in targets:
                out.append(Word(targets[key] + owner + punct, chunk[0].start, chunk[-1].end, chunk[0].kind))
                i += n
                break
        else:
            w = words[i]
            core, punct, owner = _split_end(w.text)
            if len(_norm(core)) >= 5:
                for name in long_names:
                    if _norm(core)[0] == _norm(name)[0] and \
                            difflib.SequenceMatcher(None, _norm(core), _norm(name)).ratio() >= CLOSE:
                        w = Word(name + owner + punct, w.start, w.end, w.kind)
                        break
            out.append(w)
            i += 1
    return out


def spoken(words, fillers):
    """Only the words worth reading: no ums, breaths or noises, and a word said twice in a row once."""
    fillers = {_norm(f) for f in fillers}
    out = []
    for w in words:
        if w.kind != "word" or _norm(w.text) in fillers or not _norm(w.text):
            continue
        if re.match(r"^i(?:'\w+)?\W*$", w.text):  # the transcriber sometimes writes "i" and "i'm"
            w = Word("I" + w.text[1:], w.start, w.end, w.kind)
        if out and _norm(out[-1].text) == _norm(w.text) and w.start - out[-1].end < 0.5:
            out[-1] = Word(out[-1].text, out[-1].start, w.end, out[-1].kind)  # "the the" -> "the"
            continue
        out.append(w)
    return out


def _wrap(text, chars):
    """One line, or two of about the same length, each at most chars long where the words allow."""
    if len(text) <= chars:
        return text
    words = text.split()
    best = None
    for n in range(1, len(words)):
        a, b = " ".join(words[:n]), " ".join(words[n:])
        score = (max(len(a), len(b)) > chars, abs(len(a) - len(b)))
        if best is None or score < best[0]:
            best = (score, f"{a}\n{b}")
    return best[1]


def cues(words, chars=42, lines=2, longest=6.0):
    """[(start, end, text)] captions: a new one after a pause, the end of a sentence, or when it is full."""
    groups, cur = [], []
    for w in words:
        if cur:
            text = " ".join(x.text for x in cur + [w])
            full = len(text) > chars * lines or w.end - cur[0].start > longest
            sentence = cur[-1].text[-1:] in ".?!" and len(" ".join(x.text for x in cur)) >= chars // 2
            if full or sentence or w.start - cur[-1].end > PAUSE:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    out = []
    for n, g in enumerate(groups):
        nxt = groups[n + 1][0].start if n + 1 < len(groups) else float("inf")
        end = min(max(g[-1].end + LINGER, g[0].start + SHORTEST), nxt - 0.05)
        out.append((g[0].start, max(end, g[-1].end), _wrap(" ".join(x.text for x in g), chars)))
    return out


def _time(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(found) -> str:
    return "".join(f"{n}\n{_time(a)} --> {_time(b)}\n{text}\n\n" for n, (a, b, text) in enumerate(found, 1))


def read_srt(path):
    """[(start, end, text)] of a .srt file."""
    out = []
    stamp = lambda s: (lambda h, m, rest: int(h) * 3600 + int(m) * 60 + float(rest.replace(",", ".")))(*s.split(":"))
    for block in re.split(r"\n\s*\n", Path(path).read_text().strip()):
        rows = block.splitlines()
        if len(rows) >= 2 and "-->" in rows[1]:
            a, b = (x.strip() for x in rows[1].split("-->"))
            out.append((stamp(a), stamp(b), "\n".join(rows[2:])))
    return out


def render_work(video):
    """Where what is made from a finished video is kept (its sound, its words), beside it."""
    return Path(video).parent / ".kdenlive_autocut" / "render"


def render_words(video, cfg, work=None, run=subprocess.run):
    """What is said in a finished video, word by word (transcribed once, then kept in work)."""
    work = Path(work) if work else render_work(video)
    work.mkdir(parents=True, exist_ok=True)
    wav = work / f"{Path(video).stem}-voice-clean.wav"
    if not is_fresh(wav, video):
        run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
             "-af", "highpass=f=80", str(wav)], check=True)
    return transcribe(wav, cfg, run)


def captions_for(words, cfg):
    return cues(fix_names(spoken(words, cfg.fillers), cfg.names, cfg.sounds_like),
                cfg.caption_chars, cfg.caption_lines, cfg.caption_max_seconds)


def write_captions(video, cfg, out, work=None):
    """Save the video's captions as out (.srt); returns the captions."""
    found = captions_for(render_words(video, cfg, work), cfg)
    Path(out).write_text(srt(found))
    return found
