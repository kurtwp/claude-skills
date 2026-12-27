"""A video from a script, photos and prompts, without a screen recording.

The story folder holds story.toml (what is said, the prompts, the pauses and sounds), scenes.js (what is shown)
and pics/. A computer voice reads the script until the user's own recording is given; then every sentence is
found in it and the pictures follow its timing. The scenes are drawn frame by frame in a browser and laid out as
a normal Kdenlive project: one clip, voice and sound file per scene.
"""
import difflib
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .audio import FRAME, WAV, _runs, _voiced, clean_voice, integrated_loudness, loud_voice
from .captions import srt
from .characters import FILE, choose_schemes, picture, talking_pictures
from .kdenlive import AUDIO, AV, CHAPTER_GUIDE, CHECK_GUIDE, _Project
from .media import ffmpeg_to, is_fresh, probe, work_dir
from .transcribe import transcribe

PAGE = Path(__file__).resolve().parent / "story_page"
SR, FPS = 48000, 30
LEAD, GAP, PARAGRAPH, TAIL = 0.7, 0.22, 0.5, 0.8   # seconds: before the first sentence, after each, between paragraphs, at the end
WORDS_A_SECOND = 2.4
PEAK = 0.83          # highest sample of voice and effects together
TRUE_PEAK = "aresample=192000,alimiter=limit=0.75:attack=2:release=50:level=disabled"   # also between the samples: AAC adds to it
SPLIT = re.compile(r"(?<=[.?!]) (?=[\"'A-Z0-9])")
WHEN = re.compile(r"^(e?)(\d+)([+-][\d.]+)?$")
CHUNK = 240          # frames drawn by one browser in one go
POSES = ("idle", "wave", "point", "thumb", "shrug", "plain", "up")

STARTER_TOML = '''title = "My video"

# How the computer voice should say a word it gets wrong (only until you record your own voice).
[say_as]
"GitHub" = "git hub"

# On screen with PR('start', ...) in scenes.js. "typed" is what was really typed, for the script only.
[prompts.start]
text = "Can you list these tools?"
typed = "can yuo list these tools"

[[scene]]
title = "Hello"
show = ["The title.", "The prompt types itself out."]
say = [
  "Hi, this is my video. It has two parts.",
  "And this is what I asked.",
]
hold = { 2 = 3 }                              # seconds of quiet after sentence 2 (the first is 0)
sounds = [{ at = "e2+.2", play = "keys" }]    # keys, shutter, ding, or a sound file in this folder

[[scene]]
title = "Goodbye"
show = ["Thanks for watching."]
say = ["Thanks for watching!"]
'''
STARTER_JS = '''// One scene({...}) for each [[scene]] in story.toml, in the same order. Keep the "// scene" lines: after a change
// only the scenes that changed are drawn again.
// scene
scene({html:
  E('0-.4','left:120px;top:110px;font-size:128px','My video','h','2-.2')
 +PR('start','e2-.1','left:120px;top:230px;width:1080px;--z:88px'),
 cast:(c,t,a)=>put(presenter(t,a,c(2)>0?'point':'wave'),1500,1050,1.1,(c(0)+.5)/.5)+put(buddy(t),1770,1050,1,(c(0)-.2)/.5)});
// scene
scene({html:E('0-.4','left:120px;top:200px;font-size:150px','Thanks<br>for watching!','h n'),
 cast:(c,t,a)=>put(presenter(t,a,'wave'),1500,1050,1.1,(c(0)+.4)/.5)});
'''


# ---------------------------------------------------------------- the script

def sentences(paragraph):
    return [s for s in SPLIT.split(paragraph.strip()) if s]


def read_story(folder) -> dict:
    """story.toml, checked, with each scene's sentences as [(text, ends a paragraph)]."""
    path = Path(folder) / "story.toml"
    if not path.exists():
        raise ValueError(f"there is no {path}; make one with: story new")
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"{path.name}: {e}") from None
    scenes = data.get("scene") or []
    if not scenes:
        raise ValueError(f"{path.name} has no [[scene]]")
    prompts = data.get("prompts", {})
    for n, s in enumerate(scenes):
        where = f"{path.name}, scene {n} ({s.get('title', 'no title')})"
        if not s.get("title") or not s.get("say"):
            raise ValueError(f"{where} needs a title and something to say")
        s["lines"] = []
        for paragraph in s["say"]:
            found = sentences(paragraph)
            s["lines"] += [(x, i == len(found) - 1) for i, x in enumerate(found)]
        for p in s.get("prompts", []):
            if p not in prompts:
                raise ValueError(f"{where}: no [prompts.{p}]")
        s["hold"] = {int(k): float(v) for k, v in s.get("hold", {}).items()}
        for i in s["hold"]:
            if i >= len(s["lines"]):
                raise ValueError(f"{where}: hold {i}, but the last sentence is {len(s['lines']) - 1}")
        for sound in s.get("sounds", []):
            m = WHEN.match(str(sound.get("at", "")))
            if not m or int(m[2]) >= len(s["lines"]):
                raise ValueError(f"{where}: a sound's time {sound.get('at')!r} is not a sentence of this scene, "
                                 'such as "2", "2+.5" or "e2+.1"')
            if sound.get("play") not in SOUNDS and not (Path(folder) / str(sound.get("play"))).is_file():
                raise ValueError(f"{where}: no sound {sound.get('play')!r} ({', '.join(SOUNDS)}, or a file)")
    data["prompts"] = prompts
    data.setdefault("title", Path(folder).name)
    return data


# ---------------------------------------------------------------- sounds

def _samples(path, chain="anull", before=()):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *before, "-i", str(path), "-af", chain, "-ar", str(SR), "-ac", "1",
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


def _click(rng):
    n = int(SR * 0.035)
    x = rng.normal(size=n) * np.exp(-np.linspace(0, 9, n))
    return 0.045 * rng.uniform(0.6, 1) * np.convolve(x, np.ones(6) / 6, "same")


def _keys(rng):
    out = np.zeros(int(SR * 2.7))
    for k in np.arange(0, 2.6, 0.085):
        x = _click(rng)
        a = int((k + rng.uniform(0, 0.03)) * SR)
        out[a:a + len(x)] += x
    return out


def _shutter(rng):
    a = _click(rng) * 2.2
    return np.concatenate([a, np.zeros(int(SR * 0.055)), a[::-1] * 0.6, _click(rng) * 1.6])


def _ding(rng):
    x = np.arange(int(SR * 1.1)) / SR
    tone = sum(v * np.sin(2 * np.pi * 1318 * k * x) for k, v in ((1, 1), (2, 0.5), (3.01, 0.25)))
    return 0.11 * tone * np.exp(-x * 4.5)


SOUNDS = {"keys": _keys, "shutter": _shutter, "ding": _ding}


def scene_sounds(folder, scene, begins, ends, length):
    """The scene's sound effects as one track of `length` samples; begins and ends in seconds from its start."""
    rng = np.random.default_rng(3)
    out = np.zeros(length, np.float32)
    for s in scene.get("sounds", []):
        m = WHEN.match(s["at"])
        at = (ends if m[1] else begins)[int(m[2])] + float(m[3] or 0)
        for n in range(int(s.get("times", 1))):
            x = SOUNDS[s["play"]](rng) if s["play"] in SOUNDS else _samples(Path(folder) / s["play"])
            a = max(0, round((at + n * float(s.get("every", 0.5))) * SR))
            x = np.array(x[:max(0, length - a)], np.float32) * float(s.get("volume", 1))
            f = min(400, len(x) // 3)
            if f:
                x[:f] *= np.linspace(0, 1, f)
                x[-f:] *= np.linspace(1, 0, f)
            out[a:a + len(x)] += x
    return out


# ---------------------------------------------------------------- the voice

def _has_flite():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return " flite " in out


def computer_voice(lines, say_as, work):
    """Each sentence read by ffmpeg's built-in voice; quiet of about the right length where there is none."""
    if not _has_flite():
        print("This ffmpeg has no computer voice (flite): the first cut is timed, but silent.")
        return [np.zeros(int(SR * max(0.6, len(x.split()) / WORDS_A_SECOND)), np.float32) for x in lines]

    def one(job):
        n, text = job
        for a, b in say_as.items():
            text = re.sub(rf"(?<!\w){re.escape(a)}(?!\w)", lambda _: b, text)
        name = f"say-{n}.txt"
        (work / name).write_text(text)
        try:  # run in the work folder: no path to quote inside the filter
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"flite=textfile={name}:voice=rms", "-af",
                 "atempo=0.97,highpass=f=80,equalizer=f=250:t=q:w=1:g=2,volume=-3dB", "-ar", str(SR), "-ac", "1",
                 "-f", "f32le", "-"], check=True, capture_output=True, cwd=work).stdout
        finally:
            (work / name).unlink()
        return np.frombuffer(raw, np.float32)
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, enumerate(lines)))


def _norm(word):
    return re.sub(r"[^a-z0-9]", "", word.lower())


SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}


def _tokens(texts):
    """[(token, first, last)] of the words in texts, first and last being indexes in texts.

    Numbers are written one way, so "nineteen sixty-nine" is the same as 1969 and "nine dollars" as $9.
    """
    flat = []
    for n, text in enumerate(texts):
        for w in re.split(r"[\s\-–—·/]+", text):
            if t := _norm(w):
                flat.append((t, n))
                if w.lstrip("(\"'").startswith("$"):
                    flat.append(("dollars", n))
    out, i = [], 0
    while i < len(flat):
        begin, value, group = i, None, None      # group: the last number under 100, that a year continues from
        while i < len(flat):
            t = flat[i][0]
            if t in TENS or t in SMALL:
                v = TENS.get(t, SMALL.get(t))
                if t in TENS and i + 1 < len(flat) and 0 < SMALL.get(flat[i + 1][0], 0) < 10:
                    i += 1
                    v += SMALL[flat[i][0]]
                if value is None:
                    value, group = v, v
                elif value % 100 == 0 and value and group is None:
                    value += v
                    group = 0
                elif group and 10 <= group < 100 and v >= 10:
                    value, group = value * 100 + v, 0
                else:
                    break
            elif t in ("hundred", "thousand") and value is not None:
                value, group = value * (100 if t == "hundred" else 1000), None
            elif not (t == "and" and value and group is None and i + 1 < len(flat) and flat[i + 1][0] in {**SMALL, **TENS}):
                break
            i += 1
        if value is None:
            out.append((flat[i][0], flat[i][1], flat[i][1]))
            i += 1
        else:
            out.append((str(value), flat[begin][1], flat[i - 1][1]))
    return out


def _alike(a, b, seen, least=0.78):
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0]:
        return False
    if (a, b) not in seen:
        seen[a, b] = difflib.SequenceMatcher(None, a, b).ratio()
    return seen[a, b] >= least


def _joined(a, b, whole, seen):
    """a and b are one word written as two, not a word that already matches with another beside it."""
    return a != whole and b != whole and _alike(a + b, whole, seen, 0.9)


def takes(want, heard, seen):
    """Every place in heard where the words of a sentence were said: [(first, last, score 0..1)]."""
    n, m = len(want), len(heard)
    rows = [([0.0] * (m + 1), list(range(m + 1)))]      # worth, and where the match ending here began: anywhere
    for i in range(1, n + 1):
        old, old_start = rows[-1]
        score, start = [old[0] - 0.6] + [0.0] * m, [0] * (m + 1)
        for j in range(1, m + 1):
            options = [(old[j - 1] + (1 if _alike(want[i - 1], heard[j - 1], seen) else -0.6), old_start[j - 1]),
                       (old[j] - 0.6, old_start[j]), (score[j - 1] - 0.35, start[j - 1])]
            # one word written as two, by either side
            if j > 1 and _joined(heard[j - 2], heard[j - 1], want[i - 1], seen):
                options.append((old[j - 2] + 1, old_start[j - 2]))
            if i > 1 and _joined(want[i - 2], want[i - 1], heard[j - 1], seen):
                options.append((rows[-2][0][j - 1] + 2, rows[-2][1][j - 1]))
            score[j], start[j] = max(options, key=lambda o: o[0])
        rows.append((score, start))
    score, start = rows[-1]
    best = {}
    for j in range(1, m + 1):
        if score[j] >= 0.5 * n and start[j] < j and score[j] > best.get(start[j], (0, 0))[1]:
            best[start[j]] = (j - 1, score[j])
    # of overlapping matches keep the best one
    out = []
    for a, (b, s) in sorted(best.items(), key=lambda x: -x[1][1]):
        if all(b < c or a > d for c, d, _ in out):
            out.append((a, b, s / n))
    return sorted(out)


def _nearest(want, heard):
    """The words in heard that sound most like a sentence the transcriber misheard: (first, last), or None."""
    if len(want) == 1 and len(want[0]) < 6 and 1 <= len(heard) <= 2:
        return 0, len(heard) - 1      # "Two." heard as "do", alone between its neighbours
    text, best = "".join(want), (0.0, None)
    for a in range(len(heard)):
        for b in range(a, min(len(heard), a + 2 * len(want) + 3)):
            same = difflib.SequenceMatcher(None, text, "".join(heard[a:b + 1]), autojunk=False).ratio()
            if same >= best[0]:       # of equals the later
                best = (same, (a, b))
    return best[1] if best[0] >= 0.6 else None


def find_sentences(lines, words):
    """For each sentence (first, last, sure): the heard words of its best take, or None if it was not said.

    The takes must come in the order of the script. Of two equally good ones the later counts: people stop and
    say it again until it is right. Not sure: found only by where it is and roughly how it sounds.
    """
    spoken = [n for n, w in enumerate(words) if w.kind == "word"]
    tokens = [(t, spoken[a], spoken[b]) for t, a, b in _tokens([words[n].text for n in spoken])]
    heard = [t for t, _, _ in tokens]
    wanted = [[t for t, _, _ in _tokens([line])] for line in lines]
    seen = {}
    ends = [(-1, 0.0, None)]        # (last heard word used, worth, how we got here), the worth always rising
    for want in wanted:
        added = []
        for a, b, s in takes(want, heard, seen) if want else []:
            before = max((e for e in ends if e[0] < a), key=lambda e: e[1])
            added.append((b, before[1] + s * math.sqrt(len(want)) + 0.15 * b / max(1, len(heard)), (before, a, b)))
        ends = [(e[0], e[1], (e, None, None)) for e in ends] + added
        kept = []
        for e in sorted(ends, key=lambda e: (e[0], -e[1])):
            if not kept or e[1] > kept[-1][1]:
                kept.append(e)
        ends = kept
    at, found = max(ends, key=lambda e: e[1]), []
    while at[2] is not None:
        at, a, b = at[2]
        found.append(None if a is None else (a, b, True))
    found.reverse()
    for i, want in enumerate(wanted):
        if found[i] or not want:
            continue
        a = max((f[1] + 1 for f in found[:i] if f), default=0)
        b = min((f[0] for f in found[i + 1:] if f), default=len(heard))
        if near := _nearest(want, heard[a:b]):
            found[i] = (a + near[0], a + near[1], False)
    return [f and (tokens[f[0]][1], tokens[f[1]][2], f[2]) for f in found]


def _with_lost_words(line, words, first, last):
    """(last, words said) of a take. An "um" where the script has a word the transcript lacks is that word."""
    letters = lambda texts: sum(len(t) for t, _, _ in _tokens(texts))
    said = [n for n in range(first, last + 1) if words[n].kind == "word"]
    lost = letters([line]) - letters([words[n].text for n in said])
    end = lambda texts: ([""] + [t for t, _, _ in _tokens(texts)])[-1]
    cut_off = not _alike(end([line]), end([words[n].text for n in said]), {})
    if last + 1 < len(words) and words[last + 1].kind == "filler" and (lost >= 3 or cut_off):
        last += 1
        said.append(last)
    if lost >= 3:
        said = [n for n in range(first, last + 1) if words[n].kind in ("word", "filler")]
    return last, said


def _spans(words, first, last, kept, runs, cfg):
    """[[start, end]] of the sound to use for a take, its long pauses shortened and its ums left out.

    The transcriber's word ends are good, but it stretches a word's start back over the pause before it, and stops
    a word too soon when it did not understand it. So a take begins and ends where the sound does.
    """
    def run(t):
        return next((r for r in runs if r[0] - 0.05 <= t - 0.05 <= r[1] + 0.05), None)

    def begins(w):
        return max(w.start, r[0]) if (r := run(w.end)) else w.start
    a, b = begins(words[first]), words[last].end
    after = begins(words[last + 1]) if last + 1 < len(words) else math.inf
    if (r := run(b)) and r[1] <= after + 0.02:
        b = max(b, r[1])
    b = max(b, a + 0.1)
    parts = [[max(x, a), min(y, b)] for x, y in runs if y > a and x < b] or [[a, b]]
    parts[0][0], parts[-1][1] = min(parts[0][0], a), max(parts[-1][1], b)
    for n in range(first, last + 1):      # ums
        if n not in kept:
            x, y = begins(words[n]), words[n].end
            parts = [q for p, z in parts for q in ([p, min(z, x)], [max(p, y), z]) if q[1] - q[0] > 0.02]
    spans = [parts[0]]
    for x, y in parts[1:]:
        um = any(n not in kept and spans[-1][1] - 0.05 <= words[n].end <= x + 0.05 for n in range(first, last + 1))
        if um or x - spans[-1][1] > cfg.silence_min:
            keep = min(cfg.silence_keep, x - spans[-1][1]) / 2 if not um else 0
            spans[-1][1] += keep
            spans.append([x - keep, y])
        else:
            spans[-1][1] = y
    # soft consonants at both ends, as far as it is quiet there
    before = max((y for _, y in runs if y <= a + 0.02), default=0.0)
    follow = min((x for x, _ in runs if x >= b - 0.02), default=math.inf)
    if not any(x < a - 0.02 < y for x, y in runs):
        spans[0][0] = max(spans[0][0] - cfg.pad, before, 0.0)
    if not any(x < b + 0.02 < y for x, y in runs):
        spans[-1][1] = min(spans[-1][1] + 0.15, max(follow, b))
    return spans


def own_voice(recording, lines, folder, cfg):
    """([sound of each sentence, or None], [(sentence, what was heard) to check]) from the user's recording, only read."""
    work = work_dir(folder) / "voice"
    work.mkdir(exist_ok=True)
    if not probe(recording)["audio_streams"]:
        raise ValueError(f"{recording.name} has no sound")
    key = hashlib.sha256(f"{recording}{recording.stat().st_size}{recording.stat().st_mtime_ns}".encode()).hexdigest()[:8]
    raw = work / f"{recording.stem}-{key}-voice-raw.wav"
    if not raw.exists():
        ffmpeg_to(raw, ["-i", recording, "-map", "0:a:0", *WAV])
    clean = clean_voice(raw, cfg)
    words = [w for w in transcribe(clean, cfg) if w.kind != "word" or _norm(w.text)]
    runs = [(x * FRAME, y * FRAME) for x, y in _runs(_voiced(clean, cfg)[1])]
    sound = _samples(loud_voice(clean, cfg), TRUE_PEAK)
    out, unsure = [], []
    for i, found in enumerate(find_sentences(lines, words)):
        if not found:
            out.append(None)
            continue
        first, last, sure = found
        if not sure:
            unsure.append((i, " ".join(w.text for w in words[first:last + 1])))
        last, kept = _with_lost_words(lines[i], words, first, last)
        spans = _spans(words, first, last, kept, runs, cfg)
        pieces = []
        for a, b in spans:
            x = np.array(sound[round(a * SR):round(b * SR)], np.float32)
            f = min(SR // 125, len(x) // 2)
            if f:
                x[:f] *= np.linspace(0, 1, f)
                x[-f:] *= np.linspace(1, 0, f)
            pieces.append(x)
        out.append(np.concatenate(pieces))
    return out, unsure


# ---------------------------------------------------------------- timing

def _write(path, samples):
    ffmpeg = ["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", *WAV, str(path)]
    subprocess.run(ffmpeg, input=np.asarray(samples, np.float32).tobytes(), check=True)


def lay_out(story, spoken):
    """Put the sentences on the timeline: ([scene timing], [scene voice]), each scene a whole number of frames."""
    timing, voices, t, n = [], [], 0.0, 0
    for scene in story["scene"]:
        parts, at, begins, ends = [np.zeros(round(LEAD * SR), np.float32)], round(LEAD * SR), [], []
        for i, (_, last) in enumerate(scene["lines"]):
            x = spoken[n]
            n += 1
            quiet = round((scene["hold"].get(i, 0) + (PARAGRAPH if last else GAP)) * SR)
            begins.append(at / SR)
            ends.append((at + len(x)) / SR)
            parts += [x, np.zeros(quiet, np.float32)]
            at += len(x) + quiet
        frames = math.ceil((at + TAIL * SR) / SR * FPS)
        voice = np.concatenate(parts)
        voice = np.pad(voice, (0, frames * SR // FPS - len(voice)))
        timing.append({"title": scene["title"], "start": t, "end": t + frames / FPS, "frames": frames,
                       "cues": [round(t + b, 4) for b in begins], "ends": [round(t + e, 4) for e in ends],
                       "begins": begins, "stops": ends})
        voices.append(voice)
        t += frames / FPS
    return timing, voices


def mouth(voice):
    """How far the mouth is open in each frame, 0..1."""
    r = np.sqrt((voice[:len(voice) // (SR // FPS) * (SR // FPS)].reshape(-1, SR // FPS) ** 2).mean(1))
    loud = r[r > 0.006]
    if not len(loud):
        return [0] * len(r)
    top = np.percentile(loud, 93)
    return [round(float(min(1, x / top)), 2) if x > 0.006 else 0 for x in r]


# ---------------------------------------------------------------- the picture

def browser(cfg):
    names = [cfg.browser] if cfg.browser else ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser"]
    for name in names:
        if found := shutil.which(os.path.expanduser(name)):
            return found
    raise ValueError("Chrome or Chromium is needed to draw the scenes; set browser under [story] in your settings if it is elsewhere")


def _node(jobs, work):
    if not shutil.which("node"):
        raise ValueError("Node.js 22 or newer is needed to draw the scenes")
    path = work / "jobs.json"
    path.write_text(json.dumps(jobs))
    done = subprocess.run(["node", str(PAGE / "render.js"), str(path)], stderr=subprocess.PIPE, text=True)
    if done.returncode:
        raise ValueError("the scenes could not be drawn:\n" + done.stderr.strip()[-1500:])


def _cast(folder, cfg, story, work):
    """(the cast's .js file, {role: {pose: pictures}}, {role: colour scheme})."""
    own = Path(folder) / "cast.js"
    script = own if own.exists() else cfg.cast or PAGE / "cast.js"
    if not Path(script).exists():
        raise ValueError(f"there is no {script} (cast under [story] in your settings)")
    if not cfg.characters:
        return script, {}, {"presenter": story["scheme"]} if story.get("scheme") else {}
    chosen = choose_schemes(cfg.characters, work)
    if story.get("scheme"):
        chosen = {**chosen, "presenter": story["scheme"]}
    pictures = {}
    if script == PAGE / "cast.js":
        for role in ("presenter", "helper", "buddy"):
            for pose in POSES if role != "buddy" else ("idle",):
                png = picture(cfg.characters, role, chosen.get(role), pose)
                if not png or role != "buddy" and FILE.match(png.name)[3] != pose:
                    continue
                info = probe(png)
                src = [p.absolute().as_uri() for p in (talking_pictures(png) or [png])]
                pictures.setdefault(role, {})[pose] = {"src": src, "w": info["width"], "h": info["height"]}
    return script, pictures, chosen


def write_page(folder, cfg, story, work) -> Path:
    """The page that draws the scenes; it lives in the work folder and reads scenes.js and pics/ beside story.toml."""
    folder = Path(folder)
    scenes = folder / "scenes.js"
    if not scenes.exists():
        raise ValueError(f"there is no {scenes}; make one with: story new")
    script, cast, scheme = _cast(folder, cfg, story, work_dir(folder))
    pics = folder / "pics"
    seqs = {d.name: [f"pics/{d.name}/{p.name}" for p in sorted(d.iterdir()) if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
            for d in sorted(pics.iterdir()) if d.is_dir()} if pics.is_dir() else {}
    data = folder / "data.json"
    values = {"P": {k: v["text"] for k, v in story["prompts"].items()}, "CAST": cast, "SCHEME": scheme, "SEQS": seqs,
              "DATA": json.loads(data.read_text()) if data.exists() else {}}
    safe = lambda v: json.dumps(v).replace("</", "<\\/")
    head = f'<base href="{html.escape(folder.absolute().as_uri())}/">'
    tags = "".join(f'<script src="{html.escape(Path(p).absolute().as_uri())}"></script>'
                   for p in (PAGE / "helpers.js", script, scenes, PAGE / "engine.js"))
    page = (PAGE / "page.html").read_text().replace("<head>", "<head>" + head, 1).replace(
        "<body>", "<body><script>const " + ",".join(f"{k}={safe(v)}" for k, v in values.items()) + ";</script>" + tags, 1)
    out = work / "page.html"
    out.write_text(page)
    return out


def scene_keys(folder, page, timing, amp):
    """What each scene's picture depends on. A scene also shows the end of the one before it, while it opens."""
    text = (Path(folder) / "scenes.js").read_text()
    shared, *parts = re.split(r"(?m)^// scene\b.*$", text)
    if len(parts) != len(timing):   # no "// scene" lines: any change redraws everything
        shared, parts = text, [""] * len(timing)
    files = [p for p in sorted((Path(folder) / "pics").rglob("*")) if p.is_file()]
    script = re.findall(r'<script src="file://([^"]+)"', page.read_text())
    base = hashlib.sha256((page.read_text() + shared + "".join(f"{p}{p.stat().st_mtime_ns}{p.stat().st_size}" for p in files)).encode())
    from urllib.parse import unquote
    for p in script:
        p = Path(unquote(html.unescape(p)))
        if p.name != "scenes.js":
            base.update(p.read_bytes())
    base.update((PAGE / "render.js").read_bytes())
    own = []
    for s, part in zip(timing, parts):
        a = round(s["start"] * FPS)
        own.append(json.dumps([part, s["title"], s["frames"], [round(x, 3) for x in s["begins"] + s["stops"]],
                               amp[a:a + s["frames"] + 15]]))
    return [hashlib.sha256((base.hexdigest() + (own[i - 1] if i else "") + own[i] + str(i == len(own) - 1)).encode()).hexdigest()[:16]
            for i in range(len(own))]


def draw(folder, cfg, page, timing, amp, work):
    """The picture of every scene as a video; scenes that did not change are kept. Returns their paths."""
    clips = work / "clips"
    clips.mkdir(exist_ok=True)
    timeline = work / "timeline.json"
    timeline.write_text(json.dumps({"scenes": timing, "amp": amp}))
    out = [clips / f"{key}.mp4" for key in scene_keys(folder, page, timing, amp)]
    jobs, joins = [], []
    for s, path in zip(timing, out):
        if path.exists():
            continue
        a, parts = round(s["start"] * FPS), []
        for f in range(0, s["frames"], CHUNK):
            part = clips / f"{path.stem}-{f:06d}.mp4"
            parts.append(part)
            if not part.exists():
                jobs.append({"frames": [a + f, a + min(f + CHUNK, s["frames"])], "out": str(part)})
        joins.append((path, parts))
    if joins:
        print(f"Drawing {len(joins)} of {len(timing)} scenes ...", flush=True)
    if jobs:
        workers = cfg.story_workers or max(1, min(8, (os.cpu_count() or 2) // 2))
        _node({"browser": browser(cfg), "page": str(page), "timeline": str(timeline), "workers": workers, "jobs": jobs}, work)
    for path, parts in joins:
        listing = clips / f"{path.stem}.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
        ffmpeg_to(path, ["-f", "concat", "-i", listing, "-c", "copy", "-video_track_timescale", "15360"])
        for p in (*parts, listing):
            p.unlink()
    return out


def look(folder, cfg, times=()):
    """A sheet of still pictures (times: "scene:seconds"; else the end of every sentence) and what looks wrong in them."""
    folder = Path(folder).absolute()
    story, timing, _, amp, work, _ = prepare(folder, cfg)
    if times:
        stamps = []
        for x in times:
            m = re.fullmatch(r"(\d+):([\d.]+)", x)
            if not m or int(m[1]) >= len(timing):
                raise ValueError(f"{x!r} is not SCENE:SECONDS (the first scene is 0, the last {len(timing) - 1})")
            stamps.append(min(timing[int(m[1])]["start"] + float(m[2]), timing[int(m[1])]["end"] - 0.05))
    else:
        stamps = [min(s["end"], *(c for c in s["cues"] if c > e), *([s["end"]])) - 0.15 for s in timing for e in s["ends"]]
    shots = work / "look"
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir()
    page = write_page(folder, cfg, story, work)
    timeline = work / "timeline.json"
    timeline.write_text(json.dumps({"scenes": timing, "amp": amp}))
    jobs = [{"at": round(t, 3), "out": str(shots / f"{n:03d}.jpg")} for n, t in enumerate(stamps)]
    _node({"browser": browser(cfg), "page": str(page), "timeline": str(timeline), "workers": min(4, os.cpu_count() or 1), "jobs": jobs,
           "found": str(work / "found.json")}, work)
    sheets = []
    for n in range(0, len(jobs), 12):
        sheet = shots / f"sheet-{n // 12 + 1}.jpg"
        ffmpeg_to(sheet, ["-start_number", n, "-i", shots / "%03d.jpg", "-frames:v", 1, "-vf",
                          f"scale=640:-1,tile=3x{math.ceil(min(12, len(jobs) - n) / 3)}:nb_frames={min(12, len(jobs) - n)}:padding=8:margin=8",
                          "-q:v", 3])
        sheets.append(sheet)
    notes = []
    for t, found in json.loads((work / "found.json").read_text()).items():
        n = next(i for i, s in enumerate(timing) if float(t) < s["end"])
        notes += [f"scene {n} ({timing[n]['title']}) at {float(t) - timing[n]['start']:.1f} s: {x}" for x in found]
    return sheets, list(dict.fromkeys(notes))


# ---------------------------------------------------------------- everything together

def _recording(folder, story, voice=None):
    given = voice or story.get("voice")
    if not given:
        return None
    path = Path(given).expanduser()
    path = path if path.is_absolute() else (Path.cwd() if voice else Path(folder)) / path
    if not path.exists():
        raise ValueError(f"there is no recording {path}")
    return path.absolute()


def prepare(folder, cfg, voice=None):
    """(story, timing, voices, mouth, work folder, [(scene, sentence, what to check in the recording)])."""
    folder = Path(folder).absolute()
    story = read_story(folder)
    work = work_dir(folder) / "story"
    work.mkdir(exist_ok=True)
    lines = [x for s in story["scene"] for x, _ in s["lines"]]
    recording = _recording(folder, story, voice)
    spoken, unsure = own_voice(recording, lines, folder, cfg) if recording else ([None] * len(lines), [])
    gaps = [i for i, x in enumerate(spoken) if x is None]
    missing = []
    if gaps:
        read = computer_voice([lines[i] for i in gaps], story.get("say_as", {}), work)
        tmp = work / "computer-voice.wav"
        _write(tmp, np.concatenate(read))
        level = integrated_loudness(tmp)
        tmp.unlink()
        gain = 1 if level <= -69 else 10 ** ((cfg.target_lufs - level) / 20)
        for i, x in zip(gaps, read):
            spoken[i] = np.clip(x * gain, -PEAK, PEAK)
    if recording:
        where = [(n, i) for n, s in enumerate(story["scene"]) for i in range(len(s["lines"]))]
        notes = [(i, f"not in the recording, the computer voice says it: {lines[i]}") for i in gaps]
        notes += [(i, f'heard as "{x}", listen: {lines[i]}') for i, x in unsure]
        missing = [(*where[i], x) for i, x in sorted(notes)]
    timing, voices = lay_out(story, spoken)
    return story, timing, voices, mouth(np.concatenate(voices)), work, missing


def story_path(folder) -> Path:
    folder = Path(folder).absolute()
    return folder / f"{folder.name}-story.kdenlive"


def build_story(folder, cfg, voice=None, video=True):
    """The Kdenlive project (and a finished video to watch) from the story folder; returns (project, video, places to check)."""
    folder = Path(folder).absolute()
    story, timing, voices, amp, work, missing = prepare(folder, cfg, voice)
    page = write_page(folder, cfg, story, work)
    pictures = draw(folder, cfg, page, timing, amp, work)
    names = [f"{n:02d}-{re.sub(r'[^a-z0-9]+', '-', s['title'].lower().replace(chr(39), '')).strip('-')}" for n, s in enumerate(timing, 1)]
    for kind in ("scenes", "voice-clips", "sounds"):
        shutil.rmtree(work / kind, ignore_errors=True)
        (work / kind).mkdir()
    project, guides, groups, at, mixed = _Project(folder), [], [], 0, []
    for n, (s, name) in enumerate(zip(timing, names)):
        clip = work / "scenes" / f"{name}.mp4"
        os.link(pictures[n], clip)
        said, effects = work / "voice-clips" / f"{name}.wav", work / "sounds" / f"{name}.wav"
        noise = scene_sounds(folder, story["scene"][n], s["begins"], s["stops"], len(voices[n]))
        both = np.clip(voices[n] + noise, -PEAK, PEAK)      # an effect never pushes the voice over the top
        _write(said, voices[n])
        _write(effects, both - voices[n])
        mixed.append(both)
        guides.append((at, s["title"], CHAPTER_GUIDE))
        project.place("V1", clip, AV, at, 0, s["frames"])
        project.place("A1", said, AUDIO, at, 0, s["frames"])
        project.place("A3", effects, AUDIO, at, 0, s["frames"])
        for scene, sentence, text in missing:
            if scene == n:
                guides.append((at + max(1, round(s["begins"][sentence] * FPS)), f"Check: {text}", CHECK_GUIDE))
        at += s["frames"]
    end = cfg.end_screen if story.get("end_screen", True) else None
    if end:
        lengths = project.source(end, AV)["lengths"]
        length = min(lengths["video"], lengths.get("audio", lengths["video"]))
        guides.append((at, "End screen", CHAPTER_GUIDE))
        project.place("V1", end, AV, at, 0, length)
        if "audio" in lengths:
            project.place("A3", end, AV, at, 0, length)
        at += length
    out = story_path(folder)
    if out.exists():  # it may hold the user's own edits
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(out.stat().st_mtime))
        os.replace(out, work_dir(folder) / f"{out.stem}-{stamp}.kdenlive")
    kept, used = [], set()
    for pos, text, kind in sorted(guides, key=lambda g: g[0]):
        while pos in used:
            pos += 1
        used.add(pos)
        kept.append((pos, text, kind))
    project.save(out, at, kept, groups)
    captions = [(a, b, x) for s, scene in zip(timing, story["scene"]) for a, b, (x, _) in zip(s["cues"], s["ends"], scene["lines"])]
    out.with_suffix(".srt").write_text(srt(captions))
    film = _film(folder, cfg, pictures, mixed, end, work) if video else None
    keep = {p.name for p in pictures}
    old = sorted((p for p in (work / "clips").glob("*.mp4") if p.name not in keep), key=lambda p: -p.stat().st_mtime)
    for p in old[2 * len(pictures):]:   # drawings of earlier versions: the last two are kept
        p.unlink()
    return out, film, missing


def _film(folder, cfg, pictures, mixed, end, work):
    """The project as an .mp4 without rendering it: the scenes joined as they are, with voice and sounds."""
    sound = work / "film.wav"
    _write(sound, np.concatenate(mixed))
    pictures = list(pictures)
    if end:
        info = probe(end)
        last = work / "end-screen.mp4"
        if not is_fresh(last, end):
            ffmpeg_to(last, ["-i", end, "-an", "-vf", f"scale=1920:1080,fps={FPS},format=yuv420p", "-c:v", "libx264", "-preset", "medium",
                             "-crf", 16, "-g", 30, "-bf", 0, "-video_track_timescale", 15360, "-colorspace", "bt709",
                             "-color_primaries", "bt709", "-color_trc", "bt709"])
        pictures.append(last)
        length = probe(last)["duration"]
        tail = _samples(end) if info["audio_streams"] else np.zeros(1, np.float32)
        tail = np.pad(tail[:round(length * SR)], (0, max(0, round(length * SR) - len(tail))))
        _write(sound, np.concatenate([*mixed, tail]))
    listing = work / "film.txt"
    listing.write_text("".join(f"file '{os.path.relpath(p, work)}'\n" for p in pictures))
    out = story_path(folder).with_suffix(".mp4")
    ffmpeg_to(out, ["-f", "concat", "-safe", 0, "-i", listing, "-i", sound, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "256k", "-movflags", "+faststart"])
    sound.unlink()
    return out


# ---------------------------------------------------------------- the script on paper

PRINT = """@page{size:Letter;margin:.8in .9in .85in;@bottom-center{content:"Page " counter(page) " of " counter(pages);font:11pt Arial,sans-serif}}
body{margin:0;font:19pt/1.5 Arial,"Liberation Sans",sans-serif;color:#000}h1{font-size:26pt;line-height:1.2;margin:0 0 6pt}
.n{font-size:14pt;margin:0 0 20pt}section{margin:0 0 26pt}h2{font-size:15pt;margin:0 0 8pt;padding-bottom:3pt;border-bottom:1.5pt solid #000;
display:flex;justify-content:space-between;break-after:avoid}h2 span{font-weight:400}p{margin:0 0 9pt;break-inside:avoid}
.q{font-size:12pt;line-height:1.35;color:#666;margin:0 0 9pt;break-inside:avoid;break-after:avoid}"""


def write_script(folder, cfg):
    """narration-to-print.pdf (to read aloud) and script.md (with what is shown, and each prompt as it was typed)."""
    folder = Path(folder).absolute()
    story = read_story(folder)
    work = work_dir(folder) / "story"
    work.mkdir(exist_ok=True)
    e, t = html.escape, 0.0
    body = [f"<h1>{e(story['title'])}</h1><div class=n>Read only the large text, at your own pace. If you slip, stop for a second "
            "and say the whole sentence again. Times are estimates.</div>"]
    md = [f"# {story['title']}: script\n"]
    for n, s in enumerate(story["scene"], 1):
        clock = f"{int(t) // 60}:{int(t) % 60:02d}"
        shown = [story["prompts"][p] for p in s.get("prompts", [])]
        body.append(f"<section><h2>{n}. {e(s['title'])}<span>{clock}</span></h2>"
                    + (f"<div class=q>On screen: {' / '.join(e(p['text']) for p in shown)}</div>" if shown else "")
                    + "".join(f"<p>{e(x)}</p>" for x in s["say"]) + "</section>")
        md.append(f"## {n}. {s['title']} ({clock})\n")
        for p in shown:
            md.append(f"**Prompt on screen:** {p['text']}\n" + (f"\nTyped: {p['typed']}\n" if p.get("typed") else ""))
        if s.get("show"):
            md.append("**Show:**\n\n" + "\n".join(f"- {x}" for x in s["show"]) + "\n")
        md.append("**Say:**\n\n" + "\n\n".join(s["say"]) + "\n")
        t += sum(len(x.split()) for x, _ in s["lines"]) / WORDS_A_SECOND + sum(s["hold"].values()) + LEAD + TAIL
    script = folder / "script.md"
    script.write_text("\n".join(md))
    page, pdf = work / "narration.html", folder / "narration-to-print.pdf"
    page.write_text(f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(story["title"])}</title><style>{PRINT}</style>{"".join(body)}')
    subprocess.run([browser(cfg), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", page.as_uri()],
                   check=True, capture_output=True, text=True)
    return pdf, script, t


def new_story(folder) -> list[Path]:
    """story.toml and scenes.js to start from, and an empty pics/. Never replaces a file."""
    folder = Path(folder).absolute()
    if (folder / "story.toml").exists() or (folder / "scenes.js").exists():
        raise ValueError(f"{folder} already has a story")
    (folder / "pics").mkdir(parents=True, exist_ok=True)
    (folder / "story.toml").write_text(STARTER_TOML)
    (folder / "scenes.js").write_text(STARTER_JS)
    return [folder / "story.toml", folder / "scenes.js", folder / "pics"]
