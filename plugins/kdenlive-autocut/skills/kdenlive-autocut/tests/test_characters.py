"""Cartoon characters instead of a face cam: a presenter (with an optional buddy) and a helper for pitfalls."""
import json
import subprocess
from pathlib import Path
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


# --- talking: the presenter's mouth follows the voice ---

@pytest.fixture
def talking_cast(cast):
    """The cast, with half and wide open mouth pictures for every presenter picture."""
    for png in list(cast.glob("presenter-*.png")):
        for mouth, colour in (("mid", "yellow"), ("open", "white")):
            _png(png.with_name(f"{png.stem}-{mouth}.png"), colour)
    return cast


def test_mouth_pictures_are_found_only_when_both_are_there(cast, talking_cast):
    from kdenlive_autocut.characters import talking_pictures
    still = talking_cast / "presenter-blue-wave.png"
    assert talking_pictures(still) == [still, still.with_name("presenter-blue-wave-mid.png"),
                                       still.with_name("presenter-blue-wave-open.png")]
    still.with_name("presenter-blue-wave-open.png").unlink()
    assert talking_pictures(still) is None


def test_mouth_pictures_are_not_taken_for_colour_schemes_or_poses(talking_cast):
    from kdenlive_autocut.characters import schemes
    assert schemes(talking_cast, "presenter") == ["blue", "green", "red"]
    assert picture(talking_cast, "presenter", "green", "thumb") == talking_cast / "presenter-green-wave.png"


def _runs(shapes):
    runs = []
    for s in shapes:
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    return runs


def test_the_mouth_is_closed_in_silence_and_moves_with_the_voice():
    from kdenlive_autocut.characters import mouth_shapes
    assert mouth_shapes([0.0] * 20) == [0] * 20
    levels = [0.0] * 10 + [0.05, 0.2, 0.3, 0.25, 0.1, 0.03] * 5 + [0.0] * 10  # syllables, about 5 a second
    shapes = mouth_shapes(levels)
    assert len(shapes) == len(levels)
    assert shapes[:10] == [0] * 10 and shapes[-4:] == [0] * 4
    assert {1, 2} <= set(shapes[10:40])  # half and wide open while talking


def test_the_mouth_does_not_flicker_every_frame():
    from kdenlive_autocut.characters import mouth_shapes
    import numpy as np
    shapes = mouth_shapes(np.random.default_rng(1).uniform(0.02, 0.3, 90))
    assert all(n >= 3 for _, n in _runs(shapes)[:-1])
    assert len(_runs(shapes)) > 3  # but it does move


def test_the_voice_is_measured_where_each_timeline_frame_plays(tmp_path):
    import wave
    import numpy as np
    from kdenlive_autocut.characters import voice_levels
    rate = 48000
    x = np.zeros(rate * 4)
    x[rate * 2:rate * 3] = 0.5 * np.sin(np.arange(rate) / rate * 2 * np.pi * 200)  # sound from 2 s to 3 s
    wav = tmp_path / "v.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    cap = type("C", (), {"path": wav})()
    pieces = [dict(capture=cap, start=0, speed=1.0, at=0, length=30),     # 0-1 s: quiet
              dict(capture=cap, start=60, speed=1.0, at=30, length=30)]   # 2-3 s: sound
    levels = voice_levels(pieces, 15, 30, lambda c: c.path)
    assert len(levels) == 30
    assert max(levels[:15]) < 0.01 and min(levels[16:]) > 0.2


def test_the_presenter_talks_in_the_project(tmp_path, cfg, talking_cast):
    cfg = replace(cfg, characters=talking_cast, chapter_cards=False)
    folder, path = make_folder(tmp_path / "t", 20, [S(ONE, 0, 20, chapter="Intro")], cfg)
    at, n, resource, _ = next(c for c in Project(path).clips("V2") if c[0] == 0)
    assert resource.endswith(".mov")  # a short clip with the mouth moving, in place of the still picture
    video = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json",
                                       resource], capture_output=True, text=True).stdout)["streams"][0]
    assert int(video["nb_read_frames"]) >= n and video["pix_fmt"] in ("argb", "rgba", "bgra")


def test_a_still_presenter_without_mouth_pictures(tmp_path, cfg, cast):
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder, path = make_folder(tmp_path / "s", 20, [S(ONE, 0, 20, chapter="Intro")], cfg)
    assert next(c for c in Project(path).clips("V2") if c[0] == 0)[2].endswith(".png")


def test_a_character_guide_does_not_take_the_place_of_a_chapter_guide(tmp_path, cfg, cast):
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder, path = make_folder(tmp_path / "g", 20, [S(ONE, 0, 20, chapter="Intro")], cfg)
    project = Project(path)
    every = json.loads(project.prop(project.sequence, "kdenlive:sequenceproperties.guides"))
    positions = [g["pos"] for g in every]
    assert len(positions) == len(set(positions))  # Kdenlive keeps only one guide at a frame
    assert any(g["comment"] == "Intro" for g in every) and any("Character" in g["comment"] for g in every)


def test_the_starter_presenter_can_talk(tmp_path):
    from kdenlive_autocut.characters import schemes, talking_pictures
    from kdenlive_autocut.config import load_config
    folder = load_config(local=_settings(tmp_path, "starter")).characters
    for scheme in schemes(folder, "presenter"):
        for pose in ("wave", "idle", "point", "thumb"):
            assert talking_pictures(folder / f"presenter-{scheme}-{pose}.png")


# --- how long the presenter stays ---

def _with_placements(folder, placements):
    edl = work_dir(folder) / "edl.json"
    data = json.loads(edl.read_text())
    data["characters"] = placements
    edl.write_text(json.dumps(data))


def _shown(path):
    return [(at, n) for at, n, resource, _ in Project(path).clips("V2")
            if any(w in Path(resource or "").name for w in ("presenter", "helper"))]


def test_the_presenter_stays_ten_seconds_by_default(tmp_path, cfg, cast):
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder, path = make_folder(tmp_path / "d", 20, [S(ONE, 0, 20, chapter="Intro")], cfg)
    assert _shown(path) == [(0, 300)]


def test_the_presenter_makes_way_for_the_next_character(tmp_path, cfg, cast):
    from kdenlive_autocut.kdenlive import build
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder = tmp_path / "w"
    make_folder(folder, 20, [S(ONE, 0, 20)], replace(cfg, characters=None))
    _with_placements(folder, [{"who": "presenter", "capture": ONE, "time": 0.0, "pose": "wave"},
                              {"who": "helper", "capture": ONE, "time": 6.0, "pose": "up"}])
    shown = _shown(build(folder, cfg))
    assert shown[1] == (180, 120)       # the helper is still there, for its 4 seconds
    assert shown[0][0] == 0 and shown[0][1] <= 180 - 15 and shown[0][1] >= 150   # the presenter goes just before


def test_the_presenter_ends_with_the_video(tmp_path, cfg, cast):
    from kdenlive_autocut.kdenlive import build
    cfg = replace(cfg, characters=cast, chapter_cards=False)
    folder = tmp_path / "e"
    make_folder(folder, 20, [S(ONE, 0, 20)], replace(cfg, characters=None))
    _with_placements(folder, [{"who": "presenter", "capture": ONE, "time": 14.0, "pose": "wave"}])
    assert _shown(build(folder, cfg)) == [(420, 180)]


def test_the_presenter_makes_way_for_a_chapter_card(tmp_path, cfg, cast):
    from kdenlive_autocut.kdenlive import build
    cfg = replace(cfg, characters=cast, chapter_cards=True)
    folder = tmp_path / "cc"
    make_folder(folder, 20, [S(ONE, 0, 12, chapter="Intro"), S(ONE, 12, 20, chapter="Next")], replace(cfg, characters=None))
    _with_placements(folder, [{"who": "presenter", "capture": ONE, "time": 5.0, "pose": "wave"}])
    shown = _shown(build(folder, cfg))
    assert shown and shown[0][0] == 150 and 300 <= 150 + shown[0][1] <= 345  # shortened, not left out


def test_an_empty_character_list_means_none_and_is_not_refilled(tmp_path):
    edl = tmp_path / "edl.json"
    edl.write_text(json.dumps({"segments": [], "characters": []}))
    assert read_characters(edl) == []
    edl.write_text(json.dumps({"segments": []}))
    assert read_characters(edl) is None
