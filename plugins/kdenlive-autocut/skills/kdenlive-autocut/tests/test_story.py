import json
import shutil
import subprocess
from dataclasses import replace

import numpy as np
import pytest

from kdenlive_autocut import cli, story
from kdenlive_autocut.media import probe
from kdenlive_autocut.types import Word

SMALL = '''title = "T"
[prompts.a]
text = "Log it"
typed = "log ti"
[[scene]]
title = "One"
prompts = ["a"]
say = ["Hello there my friend. This is the second one.", "A new paragraph."]
hold = { 1 = 2 }
sounds = [{ at = "e1+.1", play = "keys" }]
[[scene]]
title = "Two"
say = ["Goodbye to everybody."]
'''


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "story.toml").write_text(SMALL)
    return tmp_path


def words(text, start=0.0, step=0.4):
    return [Word(w, start + i * step, start + i * step + 0.3) for i, w in enumerate(text.split())]


def test_script_is_split_into_sentences_and_paragraphs(folder):
    lines = story.read_story(folder)["scene"][0]["lines"]
    assert lines == [("Hello there my friend.", False), ("This is the second one.", True), ("A new paragraph.", True)]


@pytest.mark.parametrize("old, new, message", [
    ('prompts = ["a"]', 'prompts = ["b"]', "prompts.b"),
    ("{ 1 = 2 }", "{ 3 = 2 }", "hold 3"),
    ('"e1+.1"', '"e7"', "not a sentence"),
    ('"keys"', '"nope"', "no sound"),
    ('title = "Two"', "", "title"),
])
def test_mistakes_in_the_script_are_named(folder, old, new, message):
    (folder / "story.toml").write_text(SMALL.replace(old, new))
    with pytest.raises(ValueError, match=message):
        story.read_story(folder)


def test_layout_is_whole_frames_with_holds(folder):
    s = story.read_story(folder)
    timing, voices = story.lay_out(s, [np.ones(story.SR, np.float32)] * 4)
    one = timing[0]
    assert one["cues"][0] == pytest.approx(story.LEAD, abs=1e-3)
    assert one["cues"][2] - one["ends"][1] == pytest.approx(2 + story.PARAGRAPH, abs=1e-3)
    assert timing[1]["start"] == pytest.approx(one["frames"] / 30)
    assert [len(v) for v in voices] == [t["frames"] * 1600 for t in timing]


def test_sounds_start_where_asked(folder):
    scene = story.read_story(folder)["scene"][0]
    x = story.scene_sounds(folder, scene, [0, 1, 2], [0.5, 1.5, 2.5], 5 * story.SR)
    assert np.flatnonzero(x)[0] / story.SR == pytest.approx(1.6, abs=0.05)


def test_the_last_good_take_is_used_and_order_kept():
    said = words("okay hello there my hello there my friend um this is the second one "
                 "this is the second one goodbye to everybody")
    found = story.find_sentences(["Hello there, my friend.", "This is the second one.", "Never said at all today.",
                                  "Goodbye to everybody."], said)
    assert found == [(4, 7, True), (14, 18, True), None, (19, 21, True)]


def test_a_sentence_repeated_in_the_script_is_found_both_times():
    said = words("thanks for watching now the other thing thanks for watching")
    assert story.find_sentences(["Thanks for watching.", "Now the other thing.", "Thanks for watching."], said) == [
        (0, 2, True), (3, 6, True), (7, 9, True)]


def test_misheard_words_still_match():
    assert story.find_sentences(["I asked Claude to catalog everything."], words("I asked Claud to catalogue everything")) == [(0, 5, True)]


@pytest.mark.parametrize("script, heard", [
    ("nineteen sixty-nine", "1969"), ("About five hundred and eighty dollars.", "about $580"), ("two hundred", "200"),
    ("twenty after four", "20 after 4"), ("nine dollars", "$9"), ("one thousand", "1,000"), ("thirty two", "32"),
    ("nineteen ninety-one", "1991"), ("one, two, three", "1 2 3")])
def test_numbers_are_the_same_said_or_written(script, heard):
    assert [t[0] for t in story._tokens([script])] == [t[0] for t in story._tokens(heard.split())]


def test_names_split_by_the_transcriber_match():
    said = words("take Thunder Clap Newman the album came out in 1969")
    assert story.find_sentences(["Take Thunderclap Newman.", "The album came out in nineteen sixty-nine."], said) == [
        (0, 3, True), (4, 9, True)]


def test_a_misheard_sentence_is_found_by_its_place_and_marked():
    said = words("shoot the spines and the backs do tell it not to guess")
    assert story.find_sentences(["Shoot the spines and the backs.", "Two.", "Tell it not to guess."], said)[1] == (6, 6, False)


def test_an_um_in_place_of_a_scripted_word_is_kept_and_a_real_one_is_not():
    said = [*words("we catalog the"), Word("[UM]", 1.3, 1.6, "filler"), *words("then we rip", 2.0)]
    assert story._with_lost_words("We catalog the CDs.", said, 0, 2) == (3, [0, 1, 2, 3])
    assert story._with_lost_words("We catalog the PC.", said, 0, 2) == (3, [0, 1, 2, 3])
    assert story._with_lost_words("We catalog the.", said, 0, 2) == (2, [0, 1, 2])


def test_a_take_begins_and_ends_with_the_sound(cfg):
    heard = [Word("1969,", 0.2, 1.0), Word("but", 1.0, 2.1), Word("no", 2.1, 2.3), Word("Next", 2.3, 4.2)]
    runs = [(0.2, 1.3), (2.0, 2.9), (4.0, 5.0)]       # "but" stretched back over the pause, "no" stopped too soon
    ((a, b),) = story._spans(heard, 1, 2, [1, 2], runs, cfg)
    assert 1.8 < a <= 2.0 and 2.9 <= b < 3.1
    ((a, b),) = story._spans(heard, 0, 0, [0], runs, cfg)
    assert a <= 0.2 and 1.3 <= b < 1.5


def test_ums_and_long_pauses_inside_a_take_are_taken_out(cfg):
    heard = [Word("we", 0.0, 0.5), Word("[UM]", 0.5, 1.0, "filler"), Word("go", 1.0, 1.5), Word("now", 1.5, 4.0)]
    spans = story._spans(heard, 0, 3, [0, 2, 3], [(0.0, 1.5), (3.6, 4.0)], cfg)
    assert len(spans) == 3 and spans[0][1] == 0.5 and spans[1][0] == 1.0
    assert sum(b - a for a, b in spans) < 2.0


def test_new_never_replaces_and_starter_is_valid(tmp_path):
    story.new_story(tmp_path / "v")
    assert len(story.read_story(tmp_path / "v")["scene"]) == 2
    with pytest.raises(ValueError, match="already"):
        story.new_story(tmp_path / "v")


def test_no_story_is_a_plain_error(tmp_path, capsys):
    assert cli.main(["story", "script", str(tmp_path)]) != 0
    assert "story new" in "".join(capsys.readouterr())


def test_recording_replaces_the_computer_voice(folder, cfg, monkeypatch):
    rec = folder / "me.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=200:d=12", str(rec)], check=True)
    said = words("hello there my friend this is the second one goodbye to everybody", 1.0)
    monkeypatch.setattr(story, "transcribe", lambda wav, c: said)
    _, timing, _, _, _, missing = story.prepare(folder, cfg, str(rec))
    assert [m[:2] for m in missing] == [(0, 2)] and "A new paragraph." in missing[0][2]
    assert timing[0]["ends"][0] - timing[0]["cues"][0] == pytest.approx(1.5, abs=0.4)
    assert rec.exists()


@pytest.mark.skipif(not (shutil.which("node") and shutil.which("google-chrome")), reason="needs Node.js and Chrome")
def test_starter_builds_and_redraws_only_what_changed(tmp_path, cfg):
    folder = tmp_path / "my video"
    story.new_story(folder)
    toml = folder / "story.toml"
    toml.write_text(toml.read_text().replace("2 = 3 ", "2 = 0.2 "))
    cfg = replace(cfg, characters=story.PAGE.parent.parent / "characters" / "starter", end_screen=None)
    project, film, missing = story.build_story(folder, cfg)
    clips = folder / ".kdenlive_autocut/story/clips"
    first = {p.name for p in clips.glob("*.mp4")}
    timing = json.loads((clips.parent / "timeline.json").read_text())["scenes"]
    assert probe(film)["duration"] == pytest.approx(timing[-1]["end"], abs=0.1)
    assert len(first) == 2 and not missing and project.exists()
    js = folder / "scenes.js"
    js.write_text(js.read_text().replace("for watching!", "for looking!"))
    story.build_story(folder, cfg, video=False)
    assert len({p.name for p in clips.glob("*.mp4")} - first) == 1
    assert list((folder / ".kdenlive_autocut").glob("my video-story-*.kdenlive"))  # the earlier project is kept
