"""Zooming in on the screen where something is typed, and back out."""
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import make_capture
from kdenlive_autocut import zoom
from kdenlive_autocut.cuts import write_edl
from kdenlive_autocut.kdenlive import build, frames
from kdenlive_autocut.media import work_dir
from kdenlive_autocut.types import Segment as S
from lxml import etree

NAME = "2026-12-12 13-00-00.mp4"


def typing_video(path, seconds=20, box=(1200, 700), typing=(6, 10), size="1920x1080", dashboard=False):
    """A still dark screen; from typing[0] to typing[1] s a line of 'text' grows at box (x, y), one character at a time."""
    x, y = box
    a, b = typing
    n = (b - a) * 60                       # pixels of text by the end
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x202020:s={size}:r=30:d={seconds}",
           "-f", "lavfi", "-i", f"color=c=white:s={n}x24:r=30:d={seconds}", "-f", "lavfi", "-i", f"sine=f=200:d={seconds}",
           # the white line slides in from behind a dark cover to the left of x: it grows as if typed
           "-f", "lavfi", "-i", f"testsrc2=s=400x300:r=30:d={seconds}",
           "-filter_complex", f"[0][1]overlay=x='{x}-{n}+min(max(t-{a},0),{b - a})*60':y={y}:eval=frame,"
           f"drawbox=x={max(x - n, 0)}:y={y}:w={min(n, x)}:h=24:color=0x202020:t=fill"
           # a system monitor that never stops moving, far from the typing
           + (f"[t];[t][3]overlay=x=100:y=100[v]" if dashboard else "[v]"),
           "-map", "[v]", "-map", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True)
    return path


def test_finds_runs_of_typing_but_not_whole_screen_changes(cfg):
    #            0    1    2    3    4    5    6    7    8    9    10   11   12   13   14 (s, 2 samples each)
    local = [0] * 4 + [1.0] * 6 + [0] * 6 + [1.0] * 2 + [0] * 4 + [3.0] * 6 + [0] * 2
    whole = [0] * 4 + [0.05] * 6 + [0] * 6 + [0.05] * 2 + [0] * 4 + [8.0] * 6 + [0] * 2
    assert zoom.moments(whole, local, cfg) == [(2.0, 5.0)]  # 1 s of typing is too short; a page change is no typing


def test_region_holds_the_typed_line_at_a_modest_zoom(tmp_path, cfg):
    video = typing_video(tmp_path / "t.mp4")
    x, y, w = zoom.region(video, 6, 10, cfg)
    h = w * 9 / 16
    assert 1920 / cfg.zoom_max - 1 <= w <= 1920 / cfg.zoom_min + 1
    assert x <= 1200 and x + w >= 1200 + 240 and y <= 700 and y + h >= 724   # all of the text stays in view
    assert 0 <= x and x + w <= 1920 and 0 <= y and y + h <= 1080 + 1


def test_a_monitor_that_always_moves_does_not_pull_the_zoom_away_from_the_typing(tmp_path, cfg):
    video = typing_video(tmp_path / "t.mp4", seconds=40, typing=(12, 16), dashboard=True)
    x, y, w = zoom.region(video, 12, 16, cfg)
    assert x <= 1200 and x + w >= 1440 and y <= 700 and y + w * 9 / 16 >= 724
    assert x > 500                                  # the monitor at 100-500 is left out


def test_no_zoom_when_the_change_is_too_wide_to_keep_in_view(tmp_path, cfg):
    video = typing_video(tmp_path / "t.mp4", box=(40, 500), typing=(6, 36), seconds=40)  # a line across the screen
    assert zoom.region(video, 6, 36, cfg) is None


def make_folder(folder, cfg, video_maker, seconds=40, words=()):
    folder.mkdir()
    cap = video_maker(folder / NAME)
    stem = work_dir(folder) / Path(NAME).stem
    shutil.copy(cap, f"{stem}-30fps.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(cap), "-vn", "-ac", "1", f"{stem}-voice-clean.wav"], check=True)
    (work_dir(folder) / f"{Path(NAME).stem}-words.json").write_text(json.dumps(
        {"words": [{"text": t, "start": a, "end": b, "kind": "word"} for t, a, b in words]}))
    write_edl(work_dir(folder) / "edl.json", [S(NAME, 0, seconds)])
    return build(folder, cfg)


def zoom_filters(project):
    root = etree.parse(str(project)).getroot()
    return [f for f in root.iter("filter") if f.findtext("property[@name='kdenlive:zoom']") == "1"]


def test_build_zooms_in_where_text_is_typed_and_back_out(tmp_path, cfg):
    project = make_folder(tmp_path / "f", cfg, lambda p: typing_video(p, seconds=40, typing=(12, 16)))
    found = zoom_filters(project)
    assert len(found) == 1
    f = found[0]
    keys = f.findtext("property[@name='rect']").split(";")
    assert len(keys) == 4 and keys[0].endswith("=0 0 1920 1080 1.000000") and keys[-1].endswith("=0 0 1920 1080 1.000000")
    assert "~=" in keys[0] and "~=" in keys[2]               # eased in and out, not a jump
    zoomed = [float(v) for v in keys[1].split("=")[1].split()]
    assert 1920 * cfg.zoom_min - 2 <= zoomed[2] <= 1920 * cfg.zoom_max + 2
    entry = f.getparent()
    assert (f.get("in"), f.get("out")) == (entry.get("in"), entry.get("out"))   # keyframes count from the clip start
    start = frames(keys[0].split("=")[0].rstrip("~"))
    assert 11 * 30 <= start <= 13 * 30
    from test_kdenlive import Project
    guides = Project(project).guides()
    assert any(text.startswith("Zoom") and abs(pos - start) <= 1 for pos, text in guides.items())


def test_no_zoom_when_turned_off_or_the_whole_screen_moves(tmp_path, cfg):
    assert zoom_filters(make_folder(tmp_path / "a", replace(cfg, zoom=False),
                                    lambda p: typing_video(p, seconds=40, typing=(12, 16)))) == []
    assert zoom_filters(make_folder(tmp_path / "b", cfg, lambda p: make_capture(p.parent, p.name, 40, size="1920x1080"))) == []


def test_zooms_keep_their_distance_and_prefer_spoken_cues(cfg):
    found = [(10.0, 14.0, 0), (20.0, 24.0, 0), (30.0, 34.0, 1), (100.0, 104.0, 0)]
    chosen = zoom.choose(found, replace(cfg, zoom_gap=40.0))
    assert [a for a, *_ in chosen] == [30.0, 100.0]   # 30 s has a cue ("look at this"); 10 and 20 are too close to it
