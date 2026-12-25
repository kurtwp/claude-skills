"""The check of a rendered video before it is uploaded."""
import subprocess

import pytest
from kdenlive_autocut import check


def render(path, audio, seconds=20, video="color=c=0x336699:s=640x360:r=30"):
    """A small 'render': `video` picture (lavfi), `audio` sound (lavfi expression for aevalsrc or a lavfi source)."""
    src = audio if "=" in audio.split(",")[0] and not audio.startswith("aevalsrc") else audio
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{video}:d={seconds}",
                    "-f", "lavfi", "-i", src, "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(path)], check=True)
    return path


VOICE = "anoisesrc=c=pink:a=0.25:d=20,highpass=f=100"            # a stand-in with a voice's spread of tones
DULL = "anoisesrc=c=pink:a=0.25:d=20,highpass=f=100,lowpass=f=1500,lowpass=f=1500"


def by_title(findings, word):
    return [f for f in findings if word in f.title.lower()]


def test_loudness_at_youtube_level_passes_and_too_quiet_is_flagged(tmp_path, cfg):
    loud = check.loudness(render(tmp_path / "a.mp4", VOICE + ",loudnorm=I=-14:TP=-2"), cfg)
    assert loud.status == "ok"
    quiet = check.loudness(render(tmp_path / "b.mp4", VOICE + ",volume=-20dB"), cfg)
    assert quiet.status == "fix" and "quiet" in quiet.title.lower()


def test_silent_gap_is_reported_with_its_time(tmp_path):
    video = render(tmp_path / "a.mp4", VOICE + ",volume='if(between(t,6,10),0,1)':eval=frame")
    f = check.silences(video)
    assert f.status == "check" and "0:06" in f.details


def test_black_or_frozen_and_silent_picture_is_reported(tmp_path):
    video = render(tmp_path / "a.mp4", VOICE + ",volume='if(between(t,5,12),0,1)':eval=frame",
                   video="testsrc2=s=640x360:r=30")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf",
                    "drawbox=c=black:t=fill:enable='between(t,5,12)'", "-c:a", "copy", str(tmp_path / "b.mp4")], check=True)
    f = check.dead_picture(tmp_path / "b.mp4")
    assert f.status == "fix" and "0:05" in f.details


def test_muffled_voice_is_flagged(tmp_path):
    assert check.dull_voice(render(tmp_path / "a.mp4", VOICE)).status == "ok"
    assert check.dull_voice(render(tmp_path / "b.mp4", DULL)).status == "check"


@pytest.mark.parametrize("text, found", [
    ("contact me at kurt.someone@example.com today", "email"),
    ("ssh admin@24.114.70.12", "public IP"),
    ("Password: hunter22", "password"),
    ("export OPENAI_API_KEY=sk-a8f3k2m9q7w1e5r6t4y8u2i0o9p3l7k1", "key or token"),
    ("call 613-555-0199 tomorrow", "phone number"),
])
def test_private_text_is_recognised(text, found):
    assert any(found in kind for kind, _ in check.private_text(text))


@pytest.mark.parametrize("text", ["ping 192.168.1.20", "Ubuntu 26.04.1 LTS", "ollama run llama3.1:8b",
                                  "nvidia-smi 595.45.04", "http://localhost:11434",
                                  # Seen on a real render: prompts with nothing typed, and OCR misreads.
                                  "kpas@192.168.1.20's password:\n\nWelcome to Ubuntu",
                                  "[sudo: authenticate] Password: ==]", "password: ff",
                                  "Mask: B55.255.255.0", "libwayland-cursor8.1.28.0-2_amd64.deb",
                                  "OLLAMA_HOST=9.0.0.0:11434", "Connection to 192.169.1.20 closed",
                                  "kpas@i92.168.1.20", "ssh 92.168.1.20"])
def test_ordinary_screen_text_is_not_private(text):
    assert check.private_text(text) == []


PROJECT = """<?xml version='1.0' encoding='utf-8'?>
<mlt LC_NUMERIC="C" producer="main_bin" version="7.43.0" root="{root}">
 <profile frame_rate_num="30" frame_rate_den="1" width="1920" height="1080"/>
 <producer id="p1" in="00:00:00.000" out="00:00:59.967"><property name="resource">clip.mp4</property></producer>
 <producer id="p2" in="00:00:00.000" out="00:00:14.967"><property name="resource">/nowhere/end-screen-guides.mp4</property></producer>
 <playlist id="pl1"><entry producer="p1" in="00:00:00.000" out="00:00:44.967"/><entry producer="p2" in="00:00:00.000" out="00:00:14.967"/></playlist>
 <tractor id="t1" in="00:00:00.000" out="00:00:59.967"><track producer="pl1"/></tractor>
</mlt>
"""


def test_project_problems_missing_file_guide_picture_and_stale_render(tmp_path):
    (tmp_path / "clip.mp4").write_bytes(b"x")
    project = tmp_path / "edit.kdenlive"
    project.write_text(PROJECT.format(root=tmp_path))
    found = check.project_problems(project, rendered_seconds=50.0)
    text = " | ".join(f"{f.status}: {f.title} {f.details}" for f in found)
    assert "fix: Missing" in text and "end-screen-guides.mp4" in text
    assert "guide" in text.lower() and "0:45" in text
    assert "length" in text.lower()           # the project is 60 s, the render 50 s


def test_report_lists_fixes_first_and_says_what_was_not_checked():
    out = check.format_report([check.Finding("ok", "Loudness", "-14.1 LUFS"), check.Finding("fix", "Silence", "0:06"),
                               check.Finding("skipped", "Private text on screen", "install tesseract-ocr")])
    lines = out.splitlines()
    assert lines[0].startswith("FIX") and "SKIPPED" in out and "1 to fix" in out


def test_check_command_prints_the_report_and_fails_when_something_needs_fixing(tmp_path, capsys):
    from kdenlive_autocut.cli import main
    video = render(tmp_path / "a.mp4", VOICE + ",volume=-20dB")
    assert main(["check", str(video), "--no-ocr"]) == 1
    out = capsys.readouterr().out
    assert "Too quiet" in out and "Result:" in out


def test_tesseract_runs_on_one_thread_each(monkeypatch):
    # Frames are read in parallel; tesseract's own threads on top of that overload the CPU (40 s a frame instead of 1 s).
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw.get("env") or {})
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(check.subprocess, "run", fake_run)
    check._ocr_frame("frame.png")
    assert seen.get("OMP_THREAD_LIMIT") == "1"
