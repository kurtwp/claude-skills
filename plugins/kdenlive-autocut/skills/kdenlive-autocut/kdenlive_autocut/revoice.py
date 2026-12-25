"""Editing a finished render again (for example a review of a video this skill already edited).

The render's sound has been cleaned and levelled once already; cleaning it again dulls the voice (heard as hollow)
and pumps the levels. When the render's Kdenlive project sits beside it and the raw voice of each recording is still
in its work folder, the voice is rebuilt instead: the project plays the raw voices, MLT renders that sound alone,
and it is lined up with the render. The rest of the skill then cleans that voice once, as for any recording.
"""
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

VOICE = re.compile(r"-voice-(?:loud|clean)\.wav$")
SPEED = re.compile(r"^\d+(?:\.\d+)?:")
GOOD_MATCH = 0.8   # the rebuilt voice must follow the render's sound this closely, or the render's own is used


def source_of(video):
    """(project, {voice as the project names it: raw voice}, missing raw voices) for a render; (None, {}, []) if none."""
    real = Path(video).resolve()
    project = real.with_suffix(".kdenlive")
    if not project.is_file():
        return None, {}, []
    text = project.read_text(errors="replace")
    root = Path(m.group(1)) if (m := re.search(r'<mlt [^>]*root="([^"]+)"', text)) else project.parent
    raws, missing = {}, []
    for value in re.findall(r'<property name="(?:warp_)?resource">([^<]+)</property>', text):
        name = SPEED.sub("", value)
        if not VOICE.search(name) or name in raws:
            continue
        raw = root / VOICE.sub("-voice-raw.wav", name)
        raws[name] = raw
        if not raw.is_file():
            missing.append(raw)
    return project, raws, missing


def raw_voice_project(project, raws):
    """The project's text with every voice it plays replaced by the raw recording, by absolute path."""
    text = Path(project).read_text(errors="replace")
    for name, raw in raws.items():
        text = text.replace(f">{name}<", f">{raw}<")
        text = re.sub(rf">(\d+(?:\.\d+)?):{re.escape(name)}<", lambda m: f">{m.group(1)}:{raw}<", text)
    if " root=" not in text.split(">", 2)[1]:
        text = text.replace("<mlt ", f'<mlt root="{Path(project).parent}" ', 1)
    return text


def offset(rebuilt, render, rate):
    """Seconds the render's sound plays later than the rebuilt voice, and how well they match (0..1)."""
    step = max(1, rate // 100)                       # 10 ms
    env = lambda x: np.log10(np.add.reduceat(x[: len(x) // step * step] ** 2, np.arange(0, len(x) // step * step, step)) + 1e-7)
    a, b = env(rebuilt), env(render)
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    best, lag = -1.0, 0
    for k in range(-50, 51):                         # up to half a second either way
        x, y = (a[: n - k], b[k:]) if k >= 0 else (a[-k:], b[: n + k])
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
        if c > best:
            best, lag = c, k
    fine = int(round(lag * step))                    # then to the sample, within one step
    x = np.abs(rebuilt[: len(rebuilt) // 4]) ; y = np.abs(render[: len(render) // 4])
    scores = []
    for k in range(fine - step, fine + step + 1):
        u, v = (x[: len(x) - k], y[k:]) if k >= 0 else (x[-k:], y[: len(y) + k])
        m = min(len(u), len(v))
        scores.append((float(np.dot(u[:m] - u[:m].mean(), v[:m] - v[:m].mean())), k))
    return max(scores)[1] / rate, best


def melt_command():
    if shutil.which("melt"):
        return ["melt"]
    if shutil.which("flatpak"):
        return ["flatpak", "run", "--command=melt", "org.kde.kdenlive"]
    return None


def _read(path, rate):
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, "<i2") / 32768


def rebuild(cap, out, work):
    """Write the voice of a render rebuilt from its recordings' raw voices to `out`. True if done; else says why."""
    project, raws, missing = source_of(cap.path)
    if project is None:
        return False
    if not raws:
        return False
    if missing:
        print(f"note: {cap.path.name} is a finished render, but the raw voice of some recordings is gone "
              f"({', '.join(p.name for p in missing)}); its own, already cleaned, sound is used", flush=True)
        return False
    melt = melt_command()
    if melt is None:
        print(f"note: {cap.path.name} is a finished render; install Kdenlive (melt) to rebuild its voice from the "
              "recordings. Its own, already cleaned, sound is used", flush=True)
        return False
    copy = Path(work) / f"{cap.path.stem}-raw-voice.kdenlive"
    copy.write_text(raw_voice_project(project, raws))
    # melt in a flatpak can only write inside the home folder, so render beside the copy
    tmp = Path(tempfile.mkdtemp(dir=work))
    try:
        sound = tmp / "voice.wav"
        subprocess.run([*melt, str(copy), "-consumer", f"avformat:{sound}", "vn=1", "video_off=1", "acodec=pcm_s16le",
                        "ar=48000", "ac=1", "real_time=-4"], capture_output=True, check=True)
        late, match = offset(_read(sound, 8000), _read(cap.path, 8000), 8000)
        if match < GOOD_MATCH:
            print(f"note: the voice rebuilt from {project.name} does not follow {cap.path.name} (match {match:.2f}; "
                  "the project was changed after rendering?); its own, already cleaned, sound is used", flush=True)
            return False
        shift = f"adelay={late * 1000:.0f}," if late > 0 else f"atrim=start={-late:.4f},asetpts=PTS-STARTPTS,"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(sound), "-af", f"{shift}apad",
                        "-t", str(cap.duration), "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(out)],
                       capture_output=True, check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"voice of {cap.path.name} rebuilt from the original recordings in {project.name} "
          f"(lined up {late * 1000:+.0f} ms, match {match:.2f}), so it is cleaned only once", flush=True)
    return True
