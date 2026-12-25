"""Checking a rendered video before it is uploaded: what YouTube viewers would notice, found before they do.

Each check gives a Finding: "fix" (should be fixed first), "check" (look at it), "ok", or "skipped" (could not
be checked, and why). Times are given as m:ss in the render.
"""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from lxml import etree

from .youtube import CHAPTER_GUIDE, youtube_chapters

ORDER = {"fix": 0, "check": 1, "skipped": 2, "ok": 3}
LOUD_RANGE = 2.0          # LUFS either side of the target that still passes
TRUE_PEAK = -1.0          # dBTP; above this YouTube's own encoding can clip
SILENCE_DB, SILENCE_S = -50, 3.0
DEAD_S = 3.0              # black, or frozen and silent, this long
DULL_DB = -13.0           # 4-8 kHz this far under 0.8-1.2 kHz in speech: muffled (a voice cleaned twice: -15; once: -7)
OCR_EVERY = 2.0           # seconds between the frames read for private text
END_SCREEN = (5.0, 20.0)  # YouTube's end screen elements need 5 to 20 s at the end


@dataclass
class Finding:
    status: str
    title: str
    details: str = ""


def mmss(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _ffmpeg_log(video, args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(video), *args, "-f", "null", "-"],
                          capture_output=True, text=True).stderr


def duration(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip() or 0)


def loudness(video, cfg):
    log = _ffmpeg_log(video, ["-vn", "-af", "ebur128=peak=true", "-ac", "2"])
    summary = log[log.rfind("Summary:"):]
    lufs = float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary).group(1).replace("-inf", "-70"))
    peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    peak = float(peak.group(1).replace("-inf", "-70")) if peak else -70.0
    text = f"{lufs:.1f} LUFS (YouTube plays {cfg.target_lufs:g}), peaks {peak:.1f} dB"
    if lufs < cfg.target_lufs - LOUD_RANGE:
        return Finding("fix", "Too quiet", text + ": YouTube does not turn quiet videos up")
    if lufs > cfg.target_lufs + LOUD_RANGE + 2:
        return Finding("check", "Louder than YouTube plays", text + ": YouTube turns it down, squashed peaks stay")
    if peak > TRUE_PEAK:
        return Finding("fix", "Peaks too high", text + f": keep peaks under {TRUE_PEAK:g} dB or they may crackle")
    return Finding("ok", "Loudness", text)


def silences(video, until=None):
    log = _ffmpeg_log(video, ["-vn", "-af", f"silencedetect=noise={SILENCE_DB}dB:d={SILENCE_S}"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    total = until or duration(video)
    gaps = [(max(a, 0), ends[i] if i < len(ends) else total) for i, a in enumerate(starts)]
    if not gaps:
        return Finding("ok", "No silent gaps")
    return Finding("check", "Silent stretches", ", ".join(f"{mmss(a)}-{mmss(b)}" for a, b in gaps)
                   + " (fine if intended, such as music-only or an end screen without sound)")


def _spans(log, start_key, end_key):
    a = [float(x) for x in re.findall(rf"{start_key}: ?([\d.]+)", log)]
    b = [float(x) for x in re.findall(rf"{end_key}: ?([\d.]+)", log)]
    return list(zip(a, b + [None] * (len(a) - len(b))))


def dead_picture(video):
    """Black stretches, and stretches where the picture is frozen and nothing is heard (a missing or stuck clip)."""
    total = duration(video)
    log = _ffmpeg_log(video, ["-an", "-vf", f"blackdetect=d={DEAD_S}:pix_th=0.05,freezedetect=n=0.001:d={DEAD_S}"])
    black = [(a, b or total) for a, b in _spans(log, "black_start", "black_end")]
    frozen = [(a, b or total) for a, b in _spans(log, "freeze_start", "freeze_end")]
    log = _ffmpeg_log(video, ["-vn", "-af", f"silencedetect=noise={SILENCE_DB}dB:d={DEAD_S}"])
    quiet = [(a, b or total) for a, b in _spans(log, "silence_start", "silence_end")]
    stuck = [(max(a, c), min(b, d)) for a, b in frozen for c, d in quiet if min(b, d) - max(a, c) >= DEAD_S]
    found = [f"black {mmss(a)}-{mmss(b)}" for a, b in black] + [f"frozen and silent {mmss(a)}-{mmss(b)}" for a, b in stuck]
    if found:
        return Finding("fix", "Black or stuck picture", ", ".join(found) + " (a missing clip, or one that stopped)")
    return Finding("ok", "No black or stuck picture")


def dull_voice(video, rate=48000):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-map", "0:a:0", "-ac", "1",
                          "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, "<i2") / 32768
    n = 4096
    frames = x[: len(x) // n * n].reshape(-1, n)
    if not len(frames):
        return Finding("skipped", "Voice clarity", "no sound")
    db = 10 * np.log10((frames ** 2).mean(1) + 1e-12)
    speech = frames[db > max(np.percentile(db, 60), db.max() - 40)]
    power = (np.abs(np.fft.rfft(speech * np.hanning(n), axis=1)) ** 2).mean(0)
    f = np.fft.rfftfreq(n, 1 / rate)
    highs = 10 * np.log10(power[(f >= 4000) & (f < 8000)].mean() / power[(f >= 800) & (f < 1200)].mean())
    if highs < DULL_DB:
        return Finding("check", "Voice may sound muffled",
                       f"the highs are {-highs:.0f} dB under the mids (clear speech: under {-DULL_DB:.0f}); "
                       "was the voice cleaned twice?")
    return Finding("ok", "Voice clarity", f"highs {-highs:.0f} dB under the mids")


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
IPV4 = re.compile(r"(?<![\w.-])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")
PHONE = re.compile(r"(?<![\w.:-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w.-])")
# The value must be on the same line: "password:" followed by the next line is a prompt with nothing typed.
PASSWORD = re.compile(r"\b(?:password|passwd|passphrase|pwd)[ \t]*[:=][ \t]*(?=\S*[A-Za-z0-9]\S*[A-Za-z0-9])\S{4,}", re.I)
SECRET = re.compile(r"(?:\b(?:api[_-]?key|secret|token|bearer)\b[^\n]{0,20}?[:= ]\s*|(?<![\w/])(?:sk|ghp|gho|xox[bp]|AKIA)[-_])"
                    r"([A-Za-z0-9_\-+/]{16,})", re.I)


def _misread(address):
    """True for what OCR makes of things that are not a public address: networks and masks (x.x.x.0, 255),
    and a home address with a digit lost or changed (92.168.1.20, 192.169.1.20)."""
    a, b, _, d = (int(n) for n in address.split("."))
    return d in (0, 255) or 255 in (a, b) or b == 168 or (a == 192 and 160 <= b <= 169)


def private_text(text):
    """[(kind, text)] of what looks private in text read off the screen."""
    found = [("email address", m) for m in EMAIL.findall(text)]
    for m in IPV4.findall(text):
        try:
            ip = ipaddress.ip_address(m)
        except ValueError:
            continue
        if ip.is_global and not _misread(m):
            found.append(("public IP address", m))
    found += [("phone number", m) for m in PHONE.findall(text)]
    found += [("password", m) for m in PASSWORD.findall(text)]
    found += [("key or token", m.group(0)) for m in SECRET.finditer(text)]
    return found


def _ocr_frame(png):
    # One thread each: the frames already run in parallel, and tesseract's own threads on top overload the CPU.
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    return subprocess.run(["tesseract", str(png), "-", "--psm", "11"], capture_output=True, text=True, env=env).stdout


def private_on_screen(video, every=OCR_EVERY):
    if not shutil.which("tesseract"):
        return Finding("skipped", "Private text on screen",
                       "needs tesseract (sudo apt install tesseract-ocr); look for emails, keys and passwords yourself")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-an", "-vf", f"fps=1/{every}",
                        f"{tmp}/%06d.png"], check=True)
        shots = sorted(Path(tmp).glob("*.png"))
        with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as pool:
            texts = list(pool.map(_ocr_frame, shots))
    seen, hits = set(), []
    for i, text in enumerate(texts):
        for kind, what in private_text(text):
            if (kind, what) not in seen:
                seen.add((kind, what))
                hits.append(f"{mmss(i * every)} {kind}: {what}")
    if hits:
        return Finding("fix", "Private text on screen", "; ".join(hits[:12]) + (" ..." if len(hits) > 12 else "")
                       + " (blur it, or check it is fake)")
    return Finding("ok", "No private text found on screen", f"read a frame every {every:g} s")


def _timeline(root):
    """(start s, length s, resource) of every clip on every track, in the project's frames per second."""
    profile = root.find("profile")
    fps = int(profile.get("frame_rate_num")) / int(profile.get("frame_rate_den")) if profile is not None else 30
    sec = lambda tc: (lambda h, m, s: int(h) * 3600 + int(m) * 60 + float(s))(*tc.split(":")) if ":" in tc else int(tc) / fps
    byid = {e.get("id"): e for e in root if e.get("id")}
    clips = []
    for playlist in root.iter("playlist"):
        if playlist.get("id") == "main_bin":
            continue
        at = 0.0
        for e in playlist:
            if e.tag == "blank":
                at += sec(e.get("length"))
            elif e.tag == "entry":
                n = sec(e.get("out")) - sec(e.get("in")) + 1 / fps
                producer = byid.get(e.get("producer"))
                resource = producer.findtext("property[@name='resource']") if producer is not None else ""
                clips.append((at, n, resource or ""))
                at += n
    return clips, fps, sec


def project_problems(project, rendered_seconds):
    root = etree.parse(str(project)).getroot()
    base = Path(root.get("root") or Path(project).parent)
    clips, fps, sec = _timeline(root)
    found = []
    missing = []
    for e in root:
        if e.tag not in ("producer", "chain"):
            continue
        res = re.sub(r"^\d+(?:\.\d+)?:", "", e.findtext("property[@name='resource']") or "")
        service = e.findtext("property[@name='mlt_service']") or ""
        if not res or service in ("color", "colour") or res in ("black", "<producer>", "<tractor>") or "." not in res:
            continue
        path = Path(res) if Path(res).is_absolute() else base / res
        if not path.exists() and path.name not in missing:
            missing.append(path.name)
    if missing:
        found.append(Finding("fix", "Missing files", ", ".join(missing) + " (Kdenlive renders these as blank or red)"))
    leftovers = sorted({(a, Path(r).name) for a, n, r in clips if re.search(r"guide|placeholder|todo", Path(r).name, re.I)})
    if leftovers:
        found.append(Finding("fix", "Guide or placeholder picture left in",
                             ", ".join(f"{name} at {mmss(a)}" for a, name in leftovers)))
    total = max((a + n for a, n, _ in clips), default=0.0)
    for tractor in root.iter("tractor"):
        if tractor.find("property[@name='kdenlive:sequenceproperties.guides']") is not None and tractor.get("out"):
            total = sec(tractor.get("out")) + 1 / fps
    if abs(total - rendered_seconds) > 1.0:
        found.append(Finding("fix", "Render length differs from the project",
                             f"project {mmss(total)}, render {mmss(rendered_seconds)}: render again after the last change?"))
    ends = [(a, n, Path(r).name) for a, n, r in clips if re.search(r"end[-_ ]?screen", Path(r).name, re.I)]
    if ends:
        a, n, name = max(ends)
        if not (END_SCREEN[0] <= n <= END_SCREEN[1] + 0.5) or total - (a + n) > 1.0:
            found.append(Finding("check", "End screen timing", f"{name} plays {n:.1f} s from {mmss(a)}; YouTube's end "
                                 f"screen needs {END_SCREEN[0]:g}-{END_SCREEN[1]:g} s at the very end"))
        else:
            found.append(Finding("ok", "End screen", f"{n:.1f} s at the end"))
    guides = None
    for tractor in root.iter("tractor"):
        guides = guides or tractor.findtext("property[@name='kdenlive:sequenceproperties.guides']")
    if guides:
        chapters = sorted((g["pos"] / fps, g["comment"]) for g in json.loads(guides) if g.get("type") == CHAPTER_GUIDE)
        if chapters:
            _, warnings = youtube_chapters(chapters, rendered_seconds)
            found.append(Finding("check", "Chapters", "; ".join(warnings)) if warnings else
                         Finding("ok", "Chapters", f"{len(chapters)} chapters fit the render"))
    return found


def check_render(video, cfg, project=None, ocr=True):
    video = Path(video)
    seconds = duration(video)
    findings = [loudness(video, cfg), silences(video, seconds), dead_picture(video), dull_voice(video)]
    findings.append(private_on_screen(video) if ocr else Finding("skipped", "Private text on screen", "--no-ocr"))
    if project is None:
        name = video.stem.removeprefix("Ren-").removeprefix("ren-")
        guess = [video.with_name(f"{name}.kdenlive"), video.with_suffix(".kdenlive")]
        project = next((p for p in guess if p.exists()), None)
    if project:
        findings.append(Finding("ok", "Project", Path(project).name))
        findings += project_problems(project, seconds)
    else:
        findings.append(Finding("skipped", "Project checks", "no .kdenlive beside the render (use --project)"))
    return findings


def format_report(findings):
    fixes = sum(f.status == "fix" for f in findings)
    looks = sum(f.status == "check" for f in findings)
    lines = [f"{f.status.upper():8s}{f.title}" + (f": {f.details}" if f.details else "")
             for f in sorted(findings, key=lambda f: ORDER[f.status])]
    verdict = "ready to upload" if not fixes and not looks else f"{fixes} to fix, {looks} to look at"
    return "\n".join(lines + ["", f"Result: {verdict}"])
