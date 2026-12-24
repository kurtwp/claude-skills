"""Chapters, a cold-open hook, a chosen subscribe spot, loud enough sound and YouTube text."""
import json
import subprocess

import pytest
from conftest import make_capture
from kdenlive_autocut.audio import integrated_loudness, loud_voice
from kdenlive_autocut.cuts import read_cover, read_edl, read_hook, write_edl
from kdenlive_autocut.kdenlive import CHAPTER_GUIDE, build, frames
from kdenlive_autocut.media import work_dir
from kdenlive_autocut.overlays import overlay_times
from kdenlive_autocut.types import Segment as S
from kdenlive_autocut.youtube import chapters, tag_problems, write_youtube, youtube_chapters
from pathlib import Path
from test_kdenlive import ONE, TWO, Project, make_folder


# --- the edit list --------------------------------------------------------------------------------

def test_chapter_and_subscribe_are_read_and_only_written_when_set(tmp_path):
    path = tmp_path / "edl.json"
    segs = [S(ONE, 0, 2, chapter="Install"), S(ONE, 2, 4), S(ONE, 4, 6, subscribe=True)]
    write_edl(path, segs)
    lines = path.read_text().splitlines()
    assert '"chapter": "Install"' in lines[1] and "chapter" not in lines[2] and "subscribe" not in lines[2]
    assert '"subscribe": true' in lines[3]
    assert read_edl(path) == segs


def test_hook_is_read_from_the_edit_list(tmp_path):
    path = tmp_path / "edl.json"
    path.write_text(json.dumps({"hook": [{"capture": ONE, "start": 5, "end": 7, "chapter": "Windows wins?"}],
                                "segments": [{"capture": ONE, "start": 0, "end": 9}]}))
    assert read_hook(path) == [S(ONE, 5, 7, chapter="Windows wins?")]
    path.write_text(json.dumps({"segments": []}))
    assert read_hook(path) == []


def test_a_bad_hook_is_reported(tmp_path):
    path = tmp_path / "edl.json"
    path.write_text(json.dumps({"hook": [{"capture": ONE, "start": 7, "end": 5}], "segments": []}))
    with pytest.raises(ValueError, match="hook 1"):
        read_hook(path)


# --- the project ----------------------------------------------------------------------------------

def chapter_guides(path):
    p = Project(path)
    return {g["pos"]: g["comment"] for g in json.loads(p.prop(p.sequence, "kdenlive:sequenceproperties.guides"))
            if g["type"] == CHAPTER_GUIDE}


def test_chapters_become_their_own_guides(tmp_path, cfg):
    _, path = make_folder(tmp_path / "c", 6, [S(ONE, 0, 3, chapter="Intro"), S(ONE, 3, 6),
                                             S(TWO, 0, 2, "cut", 1, "silence"), S(TWO, 2, 6, chapter="Install")], cfg)
    assert chapter_guides(path) == {0: "Intro", 180: "Install"}
    assert Project(path).guides()[1] == f"Capture 1: {ONE}"  # the capture guide is still there, a frame on
    # (Kdenlive keeps only one guide at a frame)


def test_hook_plays_first_and_the_video_follows_whole(tmp_path, cfg):
    folder, _ = make_folder(tmp_path / "h", 6, [S(ONE, 0, 6, chapter="Setup"), S(TWO, 0, 6)], cfg)
    edl = work_dir(folder) / "edl.json"
    data = json.loads(edl.read_text())
    edl.write_text(json.dumps({"hook": [{"capture": TWO, "start": 4, "end": 6, "chapter": "The result"}], **data}))
    p = Project(build(folder, cfg))
    assert [(c[0], c[1], frames(c[3].get("in"))) for c in p.clips("V1")] == [(0, 60, 120), (60, 180, 0), (240, 180, 0)]
    assert [c[1] for c in p.clips("A1")] == [60, 180, 180]
    assert chapter_guides(p_path := build(folder, cfg)) == {0: "The result", 60: "Setup"}
    assert "Capture 1" in Project(p_path).guides()[61]


def test_subscribe_goes_where_it_is_marked(tmp_path, cfg):
    _, path = make_folder(tmp_path / "s", 120, [S(ONE, 0, 120), S(TWO, 0, 60), S(TWO, 60, 120, subscribe=True)], cfg)
    icon, subscribe = Project(path).clips("V2")
    assert subscribe[0] == 180 * 30 and icon[0] == (180 - cfg.subscribe_delay) * 30


def test_overlay_times_follow_the_marked_subscribe(cfg):
    times = overlay_times(1250, cfg, subscribe_at=200)
    assert times[:2] == [("icon", 155), ("subscribe", 200)]
    assert [t for kind, t in times if kind == "icon"] == [155, 455, 755, 1055]
    assert overlay_times(150, cfg, subscribe_at=30) == [("icon", 0), ("subscribe", 30)]


def test_build_can_use_another_edit_list_and_name(tmp_path, cfg):
    folder, first = make_folder(tmp_path / "o", 4, [S(ONE, 0, 4)], cfg)
    other = work_dir(folder) / "edl-short.json"
    write_edl(other, [S(TWO, 0, 2)])
    out = build(folder, cfg, edl=other, out=folder / "short.kdenlive")
    assert out == folder / "short.kdenlive" and first.exists()
    assert Project(out).length("V1") == 60


# --- loudness -------------------------------------------------------------------------------------

def test_loud_voice_reaches_the_target_without_clipping(tmp_path, cfg):
    quiet = tmp_path / "x-voice-clean.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "aevalsrc='0.02*sin(2*PI*300*t)*(1+0.9*sin(2*PI*3*t))':s=48000:d=8", "-ac", "1", str(quiet)],
                   check=True)
    loud = loud_voice(quiet, cfg)
    assert loud.name == "x-voice-loud.wav"
    assert abs(integrated_loudness(loud) - cfg.target_lufs) < 1.0
    peak = subprocess.run(["ffmpeg", "-i", str(loud), "-af", "volumedetect", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    assert float(peak.split("max_volume:")[1].split()[0]) <= cfg.peak_db + 0.2
    made = loud.stat().st_mtime
    assert loud_voice(quiet, cfg) == loud and loud.stat().st_mtime == made


def test_the_project_plays_the_loud_voice(tmp_path, cfg):
    _, path = make_folder(tmp_path / "l", 3, [S(ONE, 0, 3)], cfg)
    assert "-voice-loud.wav" in Project(path).clips("A1")[0][2]


# --- YouTube --------------------------------------------------------------------------------------

def test_chapters_are_read_back_from_the_project(tmp_path, cfg):
    _, path = make_folder(tmp_path / "y", 30, [S(ONE, 0, 30, chapter="Intro"), S(TWO, 0, 30, chapter="Install")], cfg)
    assert chapters(path) == [(0.0, "Intro"), (30.0, "Install")]


def test_youtube_chapters_follow_youtubes_rules():
    lines, warnings = youtube_chapters([(0, "Intro"), (45, "Install"), (50, "Oops"), (125.4, "Test")], 400)
    assert lines == ["0:00 Intro", "0:45 Oops", "2:05 Test"]  # a chapter too short gives way to the next
    assert any("'Install'" in w for w in warnings)
    lines, warnings = youtube_chapters([(12, "Install"), (100, "Test")], 4000)
    assert lines == ["0:00:00 Install", "0:01:40 Test"]
    assert any("0:00" in w for w in warnings) and any("at least 3" in w for w in warnings)


def test_youtube_file_keeps_what_was_written_and_renews_chapters(tmp_path):
    md = tmp_path / "Ollama-youtube.md"
    write_youtube(md, ["0:00 Intro", "1:00 Install"], "Ollama")
    text = md.read_text()
    assert "0:00 Intro\n1:00 Install" in text and "## Tags" in text and "## Titles" in text
    md.write_text(text.replace("Write a short summary", "My own words"))
    write_youtube(md, ["0:00 Start", "2:00 Test"], "Ollama")
    text = md.read_text()
    assert "My own words" in text and "0:00 Start\n2:00 Test" in text and "Install" not in text


def test_tags_must_fit_youtubes_limit():
    assert tag_problems("## Tags\n\nubuntu, ollama, local ai\n") == []
    long = ", ".join(f"tag number {n}" for n in range(60))
    assert any("500" in p for p in tag_problems(f"## Tags\n\n{long}\n"))


# --- covering a frozen picture --------------------------------------------------------------------

def test_cover_shows_a_picture_instead_of_the_video_and_keeps_the_voice(tmp_path, cfg):
    folder, _ = make_folder(tmp_path / "f", 10, [S(ONE, 0, 4), S(ONE, 4, 6, "cut", 1, "silence"), S(ONE, 6, 10),
                                                S(TWO, 0, 10)], cfg)
    card = tmp_path / "card.png"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180", "-frames:v", "1", str(card)],
                   check=True)
    edl = work_dir(folder) / "edl.json"
    data = json.loads(edl.read_text())
    edl.write_text(json.dumps({"cover": [{"capture": ONE, "start": 2, "end": 8, "picture": str(card)}], **data}))
    p = Project(build(folder, cfg))
    v1 = [(c[0], c[1], c[2].endswith("card.png")) for c in p.clips("V1")]
    assert v1 == [(0, 60, False), (60, 120, True), (180, 60, False), (240, 300, False)]
    assert sum(c[1] for c in p.clips("A1")) == 540 and p.length("A1") == 540
    assert [c[0] for c in p.clips("A2")] == [0, 180, 240]  # the muted original sound goes with the video only


def test_a_cover_needs_a_picture_that_exists(tmp_path):
    path = tmp_path / "edl.json"
    path.write_text(json.dumps({"cover": [{"capture": ONE, "start": 1, "end": 2, "picture": str(tmp_path / "no.png")}],
                                "segments": []}))
    with pytest.raises(ValueError, match="no.png"):
        read_cover(path)


def test_as_listed_order_can_go_back_to_a_recording(tmp_path, cfg):
    folder, _ = make_folder(tmp_path / "o", 6, [S(ONE, 0, 3), S(TWO, 0, 6, chapter="Two"), S(ONE, 3, 6, chapter="End")], cfg)
    edl = work_dir(folder) / "edl.json"
    p = Project(build(folder, cfg))  # by default a recording plays whole, where it is first named
    assert [(c[0], c[1], frames(c[3].get("in"))) for c in p.clips("V1")] == [(0, 180, 0), (180, 180, 0)]
    edl.write_text(json.dumps({"order": "as listed", **json.loads(edl.read_text())}))
    path = build(folder, cfg)
    p = Project(path)
    assert [(c[0], c[1], frames(c[3].get("in"))) for c in p.clips("V1")] == [(0, 90, 0), (90, 180, 0), (270, 90, 90)]
    assert [c[1] for c in p.clips("A1")] == [90, 180, 90]
    assert chapter_guides(path) == {90: "Two", 270: "End"}
    assert [g for g in p.guides().values() if g.startswith("Capture")] == [f"Capture 1: {ONE}", f"Capture 2: {TWO}", f"Capture 1: {ONE}"]


# --- chapter cards --------------------------------------------------------------------------------

def cards(path):
    return [(c[0], c[1]) for c in Project(path).clips("V2") if "chapter-cards" in c[2]]


def test_each_chapter_gets_a_card_for_a_few_seconds(tmp_path, cfg):
    _, path = make_folder(tmp_path / "k", 6, [S(ONE, 0, 3, chapter="Intro"), S(ONE, 3, 6),
                                             S(TWO, 0, 6, chapter="Install")], cfg)
    n = round(cfg.chapter_card_seconds * 30)
    assert cards(path) == [(0, n), (180, n)]


def test_chapter_cards_can_be_turned_off(tmp_path, cfg):
    from dataclasses import replace
    _, path = make_folder(tmp_path / "k", 6, [S(ONE, 0, 6, chapter="Intro"), S(TWO, 0, 6)], replace(cfg, chapter_cards=False))
    assert cards(path) == []


def test_the_hook_gets_no_card_and_a_note_is_written_on_the_card(tmp_path, cfg):
    folder, _ = make_folder(tmp_path / "h", 6, [S(ONE, 0, 6, chapter="Setup"), S(TWO, 0, 6)], cfg)
    edl = work_dir(folder) / "edl.json"
    data = json.loads(edl.read_text())
    edl.write_text(json.dumps({"hook": [{"capture": TWO, "start": 4, "end": 6, "chapter": "The result"}],
                               "chapter_notes": {"Setup": "sudo apt update"}, **data}))
    path = build(folder, cfg)
    assert [c[0] for c in cards(path)] == [60]
    card = [c[2] for c in Project(path).clips("V2") if "chapter-cards" in c[2]][0]
    assert "sudo apt update" in (Path(card).with_suffix(".txt")).read_text()


def test_chapter_cards_makes_one_picture_per_chapter(tmp_path, cfg):
    from kdenlive_autocut.kdenlive import chapter_cards
    marks = {"chapters": {0: "Intro", 300: "Next"}, "subscribe": None}
    placed = chapter_cards(tmp_path, cfg, marks, [{"at": 0, "hook": False}], {})
    assert [(at, n) for at, n, _ in placed] == [(0, round(cfg.chapter_card_seconds * 30)), (300, round(cfg.chapter_card_seconds * 30))]
    assert all(p.exists() for *_, p in placed)


def test_a_chapter_card_has_a_solid_box_behind_its_words_and_is_clear_elsewhere(tmp_path):
    from kdenlive_autocut.kdenlive import chapter_card_png
    png = chapter_card_png(tmp_path, 3, "Install Ollama", "curl -fsSL https://ollama.com/install.sh | sh")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         capture_output=True, check=True).stdout
    alpha = lambda x, y: raw[(y * 1920 + x) * 4 + 3]
    assert alpha(10, 10) == 0 and alpha(1900, 1000) == 0
    assert alpha(76, 1000) == 255  # the orange edge
    assert alpha(300, 1000) > 200  # the box, below the words


def test_no_card_where_a_chapter_starts_on_a_cover_picture(tmp_path, cfg):
    from kdenlive_autocut.kdenlive import chapter_cards
    marks = {"chapters": {0: "Intro", 300: "Results", 600: "End"}, "subscribe": None}
    pieces = [{"at": 0, "length": 300, "hook": False}, {"at": 300, "length": 300, "hook": False, "cover": "graph.png"},
              {"at": 600, "length": 300, "hook": False}]
    placed = chapter_cards(tmp_path, cfg, marks, pieces, {})
    assert [at for at, *_ in placed] == [0, 600]
    assert placed[1][2].with_suffix(".txt").read_text().startswith("CHAPTER 2\n")  # numbered without gaps
