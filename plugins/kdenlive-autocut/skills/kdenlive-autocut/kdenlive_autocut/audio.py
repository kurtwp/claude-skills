import re
import subprocess
import wave
from dataclasses import replace

import numpy as np

from . import revoice
from .media import ffmpeg_to, is_fresh, work_dir
from .types import Word

WAV = ["-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le"]
FRAME = 0.02    # seconds per loudness measurement
BRIDGE = 0.15   # quieter dips inside a word
STRETCHED = 0.5 # a word longer than this without any voice-level sound has been stretched
FAINT = 0.3     # kept on each side of the loudest spot of such a word
PARTS = 0.3     # sounds of one word closer together than this all belong to it
GOES_ON = 0.4   # at most this much sound after the end of a word is added to it
MARGIN = 0.06   # kept around a trimmed word for soft consonants
# A breath: a hiss above the room noise but well under the voice, with most of its energy between 0.5 and 4 kHz
# (an "s" or "sh" has it above 4 kHz, a vowel under 1 kHz), lasting long enough not to be part of a word.
BREATH_ABOVE_ROOM = 12.0   # dB over the quietest tenth of the recording
BREATH_UNDER_VOICE = 10.0  # dB under normal speech level (its 95th percentile)
BREATH_SHORTEST = 0.18     # seconds; shorter hisses are consonants
BREATH_SIDE = 6.0          # dB: on at least one side a breath meets something this much quieter than itself;
                           # a hiss with speech right on both sides is a consonant inside a phrase
# A sniff (or a sharp breath) can be nearly as loud as the voice and reach higher, but it stands alone:
# quiet comes before and after it. An "s" standing alone like that has its energy above 4 kHz.
SNIFF_SHORTEST, SNIFF_LONGEST = 0.16, 0.6  # seconds
SNIFF_ALONE = 15.0         # dB quieter on both sides, within 0.1 s
SNIFF_LEAVES = 35.0        # a sniff is turned down to at least this many dB under the voice
BREATH_FADE = 0.06         # seconds over which a breath is turned down: smooth, no click and no hole


def extract_voice(cap, cfg):
    """The microphone track: stream 1 when OBS recorded two, otherwise the only one."""
    out = work_dir(cap.path.parent) / f"{cap.path.stem}-voice-raw.wav"
    if is_fresh(out, cap.path):
        return out
    if revoice.rebuild(cap, out, out.parent):  # a finished render: its voice comes from the original recordings
        return out
    stream = 1 if cap.audio_streams >= 2 else 0
    # silence where the track starts late or ends early, so the voice stays level with the picture
    return ffmpeg_to(out, ["-i", cap.path, "-map", f"0:a:{stream}", "-af", "aresample=async=1:first_pts=0,apad",
                           "-t", cap.duration, *WAV])


ALREADY_CLEAN_DB = -70.0   # quietest tenth of the sound under this: true silence between words, no noise to take out


def voice_chain_for(raw, cfg):
    """The cleanup for this recording. When it is already clean (a finished render, or a microphone that OBS cleaned),
    hum notches and noise reduction would only take more of the voice with them, which sounds hollow: they are left out."""
    db = loudness(raw)
    if not len(db) or np.percentile(db, 10) >= ALREADY_CLEAN_DB:
        return cfg.voice_chain
    keep = [f for f in cfg.voice_chain.split(",") if not f.startswith(("afftdn", "anlmdn", "arnndn", "bandreject"))]
    return ",".join(keep)


def clean_voice(raw, cfg):
    out = raw.with_name(raw.name.replace("-voice-raw", "-voice-clean"))
    if is_fresh(out, raw):
        return out
    return ffmpeg_to(out, ["-i", raw, "-af", voice_chain_for(raw, cfg), *WAV])


def integrated_loudness(wav) -> float:
    """Loudness of a whole file in LUFS, as YouTube measures it (EBU R128); -70 for silence."""
    err = subprocess.run(["ffmpeg", "-nostdin", "-i", str(wav), "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    found = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", err)
    return max(float(found[-1]), -70.0) if found else -70.0


def loud_voice(clean, cfg):
    """The cleaned voice brought to the target loudness, peaks held down: the sound the project plays.

    Made beside the cleaned voice, which stays as it is for transcription and for older projects.
    """
    out = clean.with_name(clean.name.replace("-voice-clean", "-voice-loud"))
    if is_fresh(out, clean, cfg.source):
        return out
    level = integrated_loudness(clean)
    gain = 0.0 if level <= -69 else cfg.target_lufs - level
    limit = 10 ** (cfg.peak_db / 20)
    for _ in range(3):  # the limiter takes a little off; make that up
        ffmpeg_to(out, ["-i", clean, "-af", f"volume={gain:.2f}dB,alimiter=limit={limit:.4f}:attack=5:release=50:"
                        "level=disabled", *WAV])
        short = cfg.target_lufs - integrated_loudness(out)
        if level <= -69 or abs(short) < 0.5:
            break
        gain += short
    found = breaths(clean, cfg) if cfg.breath_db < 0 else []
    if found:
        db = loudness(clean)
        voice = np.percentile(db, 95)
        level = lambda a, b: db[int(a / FRAME):max(int(b / FRAME), int(a / FRAME) + 1)].mean()
        _turn_down(out, [(a, b, min(cfg.breath_db, voice - SNIFF_LEAVES - level(a, b))) for a, b in found])
        print(f"breaths and sniffs turned down: {len(found)}", flush=True)
    return out


def _read(wav):
    with wave.open(str(wav)) as w:
        return w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768


def _turn_down(wav, spans):
    """Lower each (start, end, db) of a 16-bit mono wav by db, fading in and out inside the span."""
    rate, x = _read(wav)
    gain = np.ones(len(x))
    for start, end, db in spans:
        low = 10 ** (db / 20)
        a, b = int(start * rate), min(int(end * rate), len(x))
        half = min(int(BREATH_FADE * rate) // 2, (b - a) // 2)   # each fade is centred on the edge of the span
        gain[a:b] = np.minimum(gain[a:b], low)
        if half:
            ramp = np.linspace(1, low, 2 * half)
            i, j = max(a - half, 0), min(b + half, len(x))
            gain[i:a + half] = np.minimum(gain[i:a + half], ramp[2 * half - (a + half - i):])
            gain[b - half:j] = np.minimum(gain[b - half:j], ramp[::-1][:j - (b - half)])
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x * gain, -1, 32767 / 32768) * 32768).astype("<i2").tobytes())


def _bands(wav):
    """Per FRAME: level in dB, share of energy at 80-1000 Hz, and log10 of energy at 4-10 kHz over 0.5-4 kHz."""
    rate, x = _read(wav)
    size = int(rate * FRAME)
    x = x[: len(x) // size * size].reshape(-1, size)
    freqs = np.fft.rfftfreq(size, 1 / rate)
    window = np.hanning(size)
    db, low, high, mid = [], [], [], []
    for i in range(0, len(x), 4096):  # in pieces, so an hour of sound fits in memory
        part = x[i:i + 4096]
        power = np.abs(np.fft.rfft(part * window, axis=1)) ** 2 + 1e-12
        db.append(10 * np.log10((part ** 2).mean(axis=1) + 1e-10))
        low.append(power[:, (freqs > 80) & (freqs < 1000)].sum(1) / power[:, freqs > 80].sum(1))
        high.append(power[:, (freqs > 4000) & (freqs < 10000)].sum(1))
        mid.append(power[:, (freqs > 500) & (freqs < 4000)].sum(1))
    cat = lambda parts: np.concatenate(parts) if parts else np.zeros(0)
    return cat(db), cat(low), cat(high), cat(mid)


def breaths(wav, cfg):
    """(start, end) of the breaths and sniffs in a voice recording, found by their sound alone."""
    db, low, high, mid = _bands(wav)
    if not len(db):
        return []
    room, voice = np.percentile(db, 10), np.percentile(db, 95)
    hiss = (db > room + BREATH_ABOVE_ROOM) & (db < voice - BREATH_UNDER_VOICE + 3) & (low < 0.4)
    found = []
    for a, b in _runs(hiss, bridge=0.04):
        if (b - a) * FRAME < BREATH_SHORTEST or db[a:b].mean() > voice - BREATH_UNDER_VOICE:
            continue
        if np.log10(high[a:b].sum() / mid[a:b].sum()) >= -0.6:
            continue  # an "s": its energy is above 4 kHz
        side = int(0.08 / FRAME)
        level = db[a:b].mean()
        before, after = db[max(a - side, 0):a], db[b:b + side]
        if not any(len(x) and x.min() < level - BREATH_SIDE for x in (before, after)) and a and b < len(db):
            continue
        found.append((round(float(a * FRAME), 3), round(float(b * FRAME), 3)))
    side = int(0.1 / FRAME)
    for a, b in _runs((db > room + BREATH_ABOVE_ROOM) & (low < 0.5), bridge=0.04):
        if not SNIFF_SHORTEST <= (b - a) * FRAME <= SNIFF_LONGEST or a < side or b + side > len(db):
            continue
        level = db[a:b].mean()
        if db[a - side:a].min() > level - SNIFF_ALONE or db[b:b + side].min() > level - SNIFF_ALONE:
            continue
        if np.log10(high[a:b].sum() / mid[a:b].sum()) >= 0.3:
            continue  # an "s" on its own
        while a > 0 and db[a - 1] > level - SNIFF_ALONE:  # its soft start and tail belong to it
            a -= 1
        while b < len(db) and db[b] > level - SNIFF_ALONE:
            b += 1
        span = (round(float(a * FRAME), 3), round(float(b * FRAME), 3))
        if not any(x < span[1] and span[0] < y for x, y in found):
            found.append(span)
    return sorted(found)


def loudness(wav):
    """Level in dB for every FRAME of a 16-bit mono wav."""
    with wave.open(str(wav)) as w:
        size = int(w.getframerate() * FRAME)
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    x = x[: len(x) // size * size].reshape(-1, size)
    return 10 * np.log10((x ** 2).mean(axis=1) + 1e-10)


def _runs(voiced, bridge=BRIDGE):
    """(first, last+1) frame pairs of sound, with dips up to bridge seconds bridged."""
    runs = []
    for i in np.flatnonzero(voiced):
        if runs and (i - runs[-1][1]) * FRAME <= bridge + 1e-9:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    return runs


def _voiced(wav, cfg):
    db = loudness(wav)
    return db, db > (np.percentile(db, 95) if len(db) else 0) - cfg.voice_range_db


def _overlap(w, start, end):
    return min(w.end, end) - max(w.start, start)


def hidden(words, wav, cfg, shortest=0.1, apart=0.3):
    """(start, end) of the sounds in words that hold several separate ones.

    The transcriber sometimes stretches a word over an um or a throat clear next to it. Played
    alone (transcribe.listen) such a sound is recognised for what it is.
    """
    _, voiced = _voiced(wav, cfg)
    sounds = [(float(a * FRAME), float(b * FRAME)) for a, b in _runs(voiced) if (b - a) * FRAME >= shortest]
    found = set()
    for w in words:
        mine = [s for s in sounds if w.kind == "word" and _overlap(w, *s) > 0.05]
        if any(b[0] - a[1] >= apart for a, b in zip(mine, mine[1:])):
            found.update(mine)
    return sorted((round(a, 3), round(b, 3)) for a, b in found)


def split_hidden(words, sounds):
    """Give each sound in a stretched word its own place, marking those that are not speech as noise."""
    def is_noise(s):
        said = [x["kind"] for x in s["words"] if any(ch.isalnum() for ch in x["text"])]
        return bool(said) and "word" not in said

    out, noises = [], {}
    for w in words:
        mine = [s for s in sounds if w.kind == "word" and _overlap(w, s["start"], s["end"]) > 0.05]
        speech = [s for s in mine if not is_noise(s)]
        if len(mine) < 2 or not speech:
            out.append(w)
            continue
        out += [replace(w, start=round(max(w.start, s["start"] - MARGIN), 3), end=round(min(w.end, s["end"] + MARGIN), 3))
                for s in speech]
        noises.update({s["start"]: Word("[UM]", s["start"], s["end"], "noise") for s in mine if is_noise(s)})
    return sorted([*out, *noises.values()], key=lambda w: w.start)


def tighten(words, wav, cfg):
    """Whisper stretches words over the pause beside them; shrink each to where its sound is.

    It also invents text over silence, so words with no sound behind them are dropped.
    """
    db, voiced = _voiced(wav, cfg)
    if not len(db):
        return []
    faint = np.percentile(db, 95) - cfg.phantom_range_db
    out = []
    for w in words:
        first = min(int(w.start / FRAME), len(db) - 1)
        sound = db[first:max(first, int(np.ceil(w.end / FRAME))) + 1].max()
        if sound < faint or not any(ch.isalnum() for ch in w.text):
            continue
        a, b = int(w.start / FRAME), min(int(np.ceil(w.end / FRAME)), len(db))
        runs = _runs(voiced[a:b])
        if runs:
            n = max(range(len(runs)), key=lambda i: (10 ** (db[a + runs[i][0]:a + runs[i][1]] / 10)).sum())
            m = n
            while n and (runs[n][0] - runs[n - 1][1]) * FRAME < PARTS:
                n -= 1
            while m + 1 < len(runs) and (runs[m + 1][0] - runs[m][1]) * FRAME < PARTS:
                m += 1
            first, last = runs[n][0], runs[m][1]
            start = max(w.start, (a + first) * FRAME - MARGIN)
            end = min(w.end, (a + last) * FRAME + MARGIN)
            if (w.end - w.start) - (end - start) > BRIDGE:
                w = replace(w, start=round(float(start), 3), end=round(float(end), 3))
        elif w.end - w.start > STRETCHED:
            if w.kind != "word":
                continue  # an um nobody can hear, stretched over a wait
            loudest = (a + int(np.argmax(db[a:b]))) * FRAME
            w = replace(w, start=round(float(max(w.start, loudest - FAINT)), 3),
                        end=round(float(min(w.end, loudest + FAINT)), 3))
        out.append(w)
    for i, (a, b) in enumerate(zip(out, out[1:])):
        dip = _dip(voiced, a, b)
        if dip:
            out[i], out[i + 1] = replace(a, end=dip[0]), replace(b, start=dip[1])
    return _finish(out, voiced)


def _finish(words, voiced):
    """Lengthen a word whose sound goes on after the transcriber's end, up to the next word."""
    sounds = [(a * FRAME, b * FRAME) for a, b in _runs(voiced)]
    out = []
    for w, after in zip(words, [*words[1:], None]):
        rest = next((b for a, b in sounds if a < w.end < b), None)
        at = int(w.end / FRAME)
        if w.kind == "word" and rest and at < len(voiced) and voiced[at]:
            end = min(rest + MARGIN, w.end + GOES_ON, after.start if after else len(voiced) * FRAME)
            if end > w.end:
                w = replace(w, end=round(float(end), 3))
        out.append(w)
    return out


def _dip(voiced, a, b):
    """The quiet moment nearest to where two touching words meet, if there is one."""
    if b.start - a.end > 0.02:
        return None
    middle = a.end / FRAME
    lo = max(int((a.end - 0.12) / FRAME), int((a.start + a.end) / 2 / FRAME) + 1, 0)
    hi = min(int((a.end + 0.12) / FRAME), int((b.start + b.end) / 2 / FRAME), len(voiced))
    quiet = [i for i in range(lo, hi) if not voiced[i]]
    if not quiet:
        return None
    first = last = min(quiet, key=lambda i: abs(i + 0.5 - middle))
    while first - 1 in quiet:
        first -= 1
    while last + 1 in quiet:
        last += 1
    return round(first * FRAME, 3), round((last + 1) * FRAME, 3)


def unheard(words, wav, cfg, shortest=0.4):
    """(start, end) of voice-level sound that the transcript has no word for."""
    _, voiced = _voiced(wav, cfg)
    for w in words:
        voiced[int(w.start / FRAME):int(np.ceil(w.end / FRAME)) + 1] = False
    return [(round(float(a * FRAME), 2), round(float(b * FRAME), 2))
            for a, b in _runs(voiced) if (b - a) * FRAME >= shortest]
