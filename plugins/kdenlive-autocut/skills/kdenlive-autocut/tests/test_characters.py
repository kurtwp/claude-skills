"""Cartoon characters instead of a face cam: a presenter (with an optional buddy) and a helper for pitfalls."""
import json
import subprocess
from dataclasses import replace

import pytest
from kdenlive_autocut.characters import choose_schemes, picture, read_characters, suggest, timeline_frame
from kdenlive_autocut.cuts import write_edl
from kdenlive_autocut.media import work_dir
from kdenlive_autocut.types import Segment as S
from kdenlive_autocut.types import Word
from test_kdenlive import ONE, Project, make_folder


def _png(path, colour="red", size="60x120"):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={colour}:s={size}", "-frames:v", "1",
                    str(path)], check=True)
    return path


@pytest.fixture
def cast(tmp_path):
    """Three presenter schemes, three helper schemes and a buddy, in a folder as a user would set it up."""
    folder = tmp_path / "characters"
    folder.mkdir()
    for scheme, colour in (("blue", "blue"), ("green", "green"), ("red", "red")):
        for pose in ("wave", "point"):
            _png(folder / f"presenter-{scheme}-{pose}.png", colour)
    for scheme in ("orange", "purple", "teal"):
        _png(folder / f"helper-{scheme}-up.png", "orange", "80x60")
    _png(folder / "buddy.png", "black", "40x50")
    return folder


def test_each_new_video_gets_the_next_colour_scheme_and_keeps_it(tmp_path, cast, monkeypatch):
    monkeypatch.setattr("kdenlive_autocut.characters.ROTATION", tmp_path / "rotation.json")
    first, second, third, fourth = (tmp_path / f"v{i}" for i in range(4))
    for w in (first, second, third, fourth):
        w.mkdir()
    assert choose_schemes(cast, first) == {"presenter": "blue", "helper": "orange"}
    assert choose_schemes(cast, second) == {"presenter": "green", "helper": "purple"}
    assert choose_schemes(cast, first) == {"presenter": "blue", "helper": "orange"}  # a rebuild keeps its own
    assert choose_schemes(cast, third) == {"presenter": "red", "helper": "teal"}
    assert choose_schemes(cast, fourth) == {"presenter": "blue", "helper": "orange"}  # and round again


def test_the_buddy_is_the_same_whatever_the_scheme(cast):
    assert picture(cast, "buddy", "blue", "wave") == picture(cast, "buddy", "red", "point") == cast / "buddy.png"
    assert picture(cast, "presenter", "green", "point") == cast / "presenter-green-point.png"
    assert picture(cast, "presenter", "green", "thumb") == cast / "presenter-green-wave.png"  # missing pose: another


def test_suggestions_presenter_at_start_and_chapters_helper_at_pitfalls(cfg):
    cfg = replace(cfg, helper_gap=30.0)
    segments = [S(ONE, 0, 10, chapter="Intro"), S(ONE, 10, 12, "cut", 1, "silence"), S(ONE, 12, 100, chapter="Install")]
    words = {ONE: [Word("Hello", 0.5, 0.9), Word("make", 11.0, 11.2), Word("sure", 11.2, 11.5),  # in a cut
                   Word("Be", 20.0, 20.2), Word("careful", 20.2, 20.6), Word("here", 20.6, 20.9),
                   Word("watch", 30.0, 30.3), Word("out", 30.3, 30.5),  # too soon after the last one
                   Word("Don't", 60.0, 60.2), Word("forget", 60.2, 60.6)]}
    found = suggest(segments, words, cfg)
    assert [(c["who"], c["capture"], c["time"]) for c in found] == [
        ("presenter+buddy", ONE, 0.0), ("presenter", ONE, 12.0), ("helper", ONE, 20.0), ("helper", ONE, 60.0)]
    assert found[2]["note"] == "be careful" and found[3]["note"] == "don't forget"


def test_a_capture_time_finds_its_place_on_the_timeline():
    pieces = [dict(capture=type("C", (), {"path": type("P", (), {"name": ONE})()})(), start=0, end=60, speed=1.0,
                   at=0, length=60),
              dict(capture=type("C", (), {"path": type("P", (), {"name": ONE})()})(), start=120, end=300, speed=3.0,
                   at=60, length=60)]
    assert timeline_frame(pieces, ONE, 1.0) == 30
    assert timeline_frame(pieces, ONE, 2.5) is None  # cut
    assert timeline_frame(pieces, ONE, 7.0) == 60 + 30


def test_the_project_shows_the_characters_with_guides_and_remembers_them(tmp_path, cfg, cast):
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder, path = make_folder(tmp_path / "c", 20, [S(ONE, 0, 20, chapter="Intro")], cfg)
    v2 = [c for c in Project(path).clips("V2") if "characters" in (c[2] or "") or "presenter" in (c[2] or "")]
    assert v2 and v2[0][0] == 0
    assert any("Character: presenter" in g for g in Project(path).guides().values())
    saved = read_characters(work_dir(folder) / "edl.json")
    assert saved and saved[0]["who"] == "presenter+buddy"  # written into the edit list to be changed and rebuilt
    assert json.loads((work_dir(folder) / "characters.json").read_text())["presenter"] == "blue"


def test_no_characters_without_the_setting(tmp_path, cfg):
    folder, path = make_folder(tmp_path / "n", 10, [S(ONE, 0, 10)], replace(cfg, characters=None))
    assert read_characters(work_dir(folder) / "edl.json") is None
    assert not any("Character" in g for g in Project(path).guides().values())


def test_a_placement_in_a_cut_is_left_out_and_said(tmp_path, cfg, cast):
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder = tmp_path / "k"
    make_folder(folder, 10, [S(ONE, 0, 4), S(ONE, 4, 10, "cut", 1, "silence")], replace(cfg, characters=None))
    edl = work_dir(folder) / "edl.json"
    data = json.loads(edl.read_text())
    data["characters"] = [{"who": "helper", "capture": ONE, "time": 6.0, "pose": "up", "note": "careful"}]
    edl.write_text(json.dumps(data))
    from kdenlive_autocut.kdenlive import build
    path = build(folder, cfg)
    assert not any("Character" in g for g in Project(path).guides().values())


def test_a_moment_right_where_a_kept_part_starts_after_a_cut_is_found():
    cap = type("C", (), {"path": type("P", (), {"name": ONE})()})()
    pieces = [dict(capture=cap, start=20, end=600, speed=1.0, at=0, length=580)]  # 0.65 s * 30 = 19.5 -> 20
    assert timeline_frame(pieces, ONE, 0.65) == 0


def _settings(tmp_path, value):
    mine = tmp_path / "mine.toml"
    mine.write_text(f'[characters]\ncharacters = "{value}"\n')
    return mine


def test_characters_are_off_unless_set():
    from kdenlive_autocut.config import load_config
    assert load_config(local=None).characters is None


def test_the_starter_set_comes_with_the_skill(tmp_path):
    from kdenlive_autocut.characters import schemes
    from kdenlive_autocut.config import load_config
    folder = load_config(local=_settings(tmp_path, "starter")).characters
    assert folder.is_dir() and folder.name == "starter"
    assert len(schemes(folder, "presenter")) == 3 and len(schemes(folder, "helper")) == 3
    for scheme in schemes(folder, "presenter"):
        for pose in ("wave", "idle", "point", "thumb"):
            assert (folder / f"presenter-{scheme}-{pose}.png").exists()
    for scheme in schemes(folder, "helper"):
        for pose in ("plain", "wave", "up"):
            assert (folder / f"helper-{scheme}-{pose}.png").exists()


def test_your_own_folder_is_used(tmp_path, cast):
    from kdenlive_autocut.config import load_config
    assert load_config(local=_settings(tmp_path, cast)).characters == cast


def test_a_missing_folder_is_said_plainly(tmp_path):
    from kdenlive_autocut.config import load_config
    with pytest.raises(ValueError, match="characters folder .* does not exist"):
        load_config(local=_settings(tmp_path, tmp_path / "nowhere"))


def test_a_folder_without_character_pictures_is_said_plainly(tmp_path, cfg):
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "notes.txt").write_text("hi")
    with pytest.raises(ValueError, match="no presenter-<scheme>-<pose>.png or helper-"):
        make_folder(tmp_path / "e", 10, [S(ONE, 0, 10)], replace(cfg, characters=empty, chapter_cards=False))


def test_the_rotation_is_kept_in_your_settings_folder_not_the_characters_folder(tmp_path, cast, monkeypatch):
    monkeypatch.setattr("kdenlive_autocut.characters.ROTATION", tmp_path / "settings" / "rotation.json")
    (tmp_path / "v").mkdir()
    choose_schemes(cast, tmp_path / "v")
    assert not (cast / "rotation.json").exists()
    assert json.loads((tmp_path / "settings" / "rotation.json").read_text())[str(cast)]["presenter"] == "blue"
