"""The short version: a keep-list of the essential sentences, built as a second project."""
import json
import subprocess

import pytest
from kdenlive_autocut.kdenlive import CHAPTER_GUIDE, frames
from kdenlive_autocut.media import probe, work_dir
from kdenlive_autocut.short import build_short, caption_png, plan, read_keep, short_layout
from kdenlive_autocut.types import Segment as S
from test_kdenlive import ONE, TWO, Project, make_folder


def keep_file(folder, hook=(), keep=()):
    path = work_dir(folder) / "short.json"
    path.write_text(json.dumps({"hook": list(hook), "keep": list(keep)}))
    return path


@pytest.fixture(scope="module")
def full(tmp_path_factory, session_cfg):
    """Two 40 s recordings; the first has a 20 s wait the full edit plays at 3x, and a cut."""
    segments = [S(ONE, 0, 5), S(ONE, 5, 7, "cut", 1, "silence"), S(ONE, 7, 10),
                S(ONE, 10, 30, "speed", 3, "wait"), S(ONE, 30, 40), S(TWO, 0, 40)]
    return make_folder(tmp_path_factory.mktemp("s") / "lab", 40, segments, session_cfg)


def test_keep_list_is_read_and_checked(tmp_path):
    path = tmp_path / "short.json"
    path.write_text(json.dumps({"keep": [{"capture": ONE, "start": 1, "end": 4, "say": "hello", "why": "intro",
                                          "caption": "sudo apt update", "zoom": [100, 50, 960]}]}))
    hook, keep = read_keep(path)
    assert hook == [] and keep[0].caption == "sudo apt update" and keep[0].zoom == (100, 50, 960)
    path.write_text(json.dumps({"keep": [{"capture": ONE, "start": 4, "end": 1}]}))
    with pytest.raises(ValueError, match="keep 1"):
        read_keep(path)
    path.write_text(json.dumps({"keep": [{"capture": ONE, "start": 1, "end": 4, "zoom": [1500, 0, 960]}]}))
    with pytest.raises(ValueError, match="zoom"):
        read_keep(path)


def test_pieces_follow_the_keep_list_and_skip_what_the_full_edit_cuts(full, cfg):
    folder, _ = full
    path = keep_file(folder, keep=[{"capture": TWO, "start": 10, "end": 12}, {"capture": ONE, "start": 3, "end": 9}])
    pieces, total, marks, captions = short_layout(folder, path, cfg)
    assert [(p["capture"].path.name, p["start"], p["end"]) for p in pieces] == [
        (TWO, 300, 360), (ONE, 90, 150), (ONE, 210, 270)]
    assert [p["at"] for p in pieces] == [0, 60, 120] and total == 180


def test_long_waits_are_cut_down_hard_keeping_their_end(full, cfg):
    folder, _ = full
    path = keep_file(folder, keep=[{"capture": ONE, "start": 8, "end": 32}])
    pieces, total, *_ = short_layout(folder, path, cfg)
    wait = [p for p in pieces if p["speed"] != 1]
    assert len(wait) == 1 and wait[0]["end"] == 30 * 30
    assert wait[0]["length"] <= cfg.short_wait * 30
    assert total == 2 * 30 + wait[0]["length"] + 2 * 30


def test_hook_comes_first_with_its_chapter(full, cfg):
    folder, _ = full
    path = keep_file(folder, hook=[{"capture": TWO, "start": 30, "end": 35, "chapter": "The result"}],
                     keep=[{"capture": ONE, "start": 0, "end": 5, "chapter": "Intro", "subscribe": True}])
    pieces, total, marks, _ = short_layout(folder, path, cfg)
    assert pieces[0]["hook"] and pieces[0]["start"] == 900 and not pieces[1]["hook"]
    assert marks == {"chapters": {0: "The result", 150: "Intro"}, "subscribe": 150}


def test_caption_is_a_transparent_full_frame_picture(tmp_path):
    png = caption_png(tmp_path, "sudo apt update && sudo apt upgrade -y")
    stream = probe(png)["streams"][0]
    assert (stream["width"], stream["height"]) == (1920, 1080) and "a" in stream["pix_fmt"]
    assert caption_png(tmp_path, "sudo apt update && sudo apt upgrade -y") == png
    rgba = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                          capture_output=True, check=True).stdout
    assert rgba[3] == 0  # the top left corner lets the video through
    assert max(rgba[3 + 4 * (1920 * 930 + 200)::4][:1]) > 0  # the caption box at the bottom does not


def test_short_project_is_built_beside_the_full_one(full, cfg):
    folder, full_project = full
    before = full_project.read_bytes()
    path = keep_file(folder, keep=[
        {"capture": ONE, "start": 0, "end": 5, "chapter": "Intro"},
        {"capture": ONE, "start": 30, "end": 36, "caption": "nvidia-smi", "zoom": [480, 270, 960], "chapter": "Check"},
        {"capture": TWO, "start": 0, "end": 20, "chapter": "Result"}])
    out = build_short(folder, cfg, path)
    assert out == folder / "lab-short.kdenlive" and full_project.read_bytes() == before
    p = Project(out)
    assert p.length("V1") == 31 * 30
    guides = json.loads(p.prop(p.sequence, "kdenlive:sequenceproperties.guides"))
    assert {g["pos"]: g["comment"] for g in guides if g["type"] == CHAPTER_GUIDE} == {0: "Intro", 150: "Check", 330: "Result"}
    caption = [c for c in p.clips("V2") if c[2].endswith(".png") and "chapter-cards" not in c[2]]
    assert [(c[0], c[1]) for c in caption] == [(270, 60)]  # between the chapter cards at 150 and 330
    zoomed = p.clips("V1")[1][3].findtext("filter/property[@name='rect']")
    assert zoomed == "00:00:00.000=-960 -540 3840 2160 1.000000"
    assert "-voice-loud.wav" in p.clips("A1")[0][2]


def test_plan_shows_each_piece_and_the_length_against_the_target(full, cfg):
    folder, _ = full
    path = keep_file(folder, keep=[{"capture": ONE, "start": 0, "end": 5, "say": "Hello there", "why": "intro",
                                    "caption": "ls"}])
    text = plan(folder, cfg, path)
    assert "0:00" in text and "Hello there" in text and "intro" in text and "caption: ls" in text
    assert "Short version: 0:05" in text and "target" in text


def test_a_wait_item_plays_its_end_fast_without_the_voice(full, cfg):
    folder, _ = full
    path = keep_file(folder, keep=[{"capture": ONE, "start": 0, "end": 5},
                                   {"capture": TWO, "start": 0, "end": 40, "wait": True}])
    pieces, total, *_ = short_layout(folder, path, cfg)
    assert len(pieces) == 2 and pieces[1]["silent"] and not pieces[0]["silent"]
    assert pieces[1]["end"] == 1200 and pieces[1]["speed"] == round(40 / cfg.short_wait, 2)
    assert pieces[1]["length"] <= cfg.short_wait * 30
    p = Project(build_short(folder, cfg, path, folder / "w.kdenlive"))
    assert len(p.clips("V1")) == 2 and len(p.clips("A1")) == 1


def test_short_version_follows_another_edit_list_and_its_covers(full, cfg, tmp_path):
    folder, _ = full
    card = tmp_path / "c.png"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x180", "-frames:v", "1", str(card)],
                   check=True)
    other = work_dir(folder) / "edl-other.json"
    other.write_text(json.dumps({"cover": [{"capture": TWO, "start": 0, "end": 2, "picture": str(card)}],
                                 "segments": [{"capture": ONE, "start": 0, "end": 40}, {"capture": TWO, "start": 0, "end": 40}]}))
    path = keep_file(folder, keep=[{"capture": ONE, "start": 5, "end": 7}, {"capture": TWO, "start": 0, "end": 4}])
    pieces, total, *_ = short_layout(folder, path, cfg, edl=other)
    assert total == 180  # 5-7 is kept: this edit list does not cut it
    assert [(p["at"], p["length"], p["cover"] == card) for p in pieces] == [(0, 60, False), (60, 60, True), (120, 60, False)]


def test_plan_places_each_piece_even_when_the_hook_repeats_a_later_one(full, cfg):
    folder, _ = full
    path = keep_file(folder, hook=[{"capture": TWO, "start": 10, "end": 12, "say": "the hook"}],
                     keep=[{"capture": ONE, "start": 0, "end": 2, "say": "first"},
                           {"capture": TWO, "start": 10, "end": 14, "say": "the hook again, longer"},
                           {"capture": TWO, "start": 20, "end": 22, "say": "last"}])
    text = plan(folder, cfg, path)
    assert "0:00  HOOK" in text and "0:02  " in text and "0:04  " in text and "0:08  " in text
