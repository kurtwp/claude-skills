from dataclasses import replace
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import make_capture
from kdenlive_autocut.cuts import write_edl
from kdenlive_autocut.kdenlive import build, frames
from kdenlive_autocut.media import work_dir
from kdenlive_autocut.types import Segment as S
from lxml import etree

REFERENCE = Path(__file__).parent / "fixtures" / "reference.kdenlive"
ONE, TWO = "2026-12-12 13-00-00.mp4", "2026-12-12 14-00-00.mp4"


def make_folder(folder, seconds, segments, cfg):
    """A capture folder as it looks after `run`: small stand-ins for the converted files."""
    folder.mkdir()
    for name in (ONE, TWO):
        cap = make_capture(folder, name, seconds, size="160x90")
        stem = work_dir(folder) / Path(name).stem
        shutil.copy(cap, f"{stem}-30fps.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(cap), "-vn", "-ac", "1", f"{stem}-voice-clean.wav"], check=True)
    write_edl(work_dir(folder) / "edl.json", segments)
    return folder, build(folder, cfg)


@pytest.fixture(scope="module")
def short(tmp_path_factory, session_cfg):
    segments = [S(ONE, 0, 2), S(ONE, 2, 4, "cut", 1, "silence"), S(ONE, 4, 8),
                S(ONE, 8, 11, "speed", 3, "wait"), S(ONE, 11, 12),
                S(TWO, 0, 3), S(TWO, 3, 5, "cut", 1, "repeated take", True), S(TWO, 5, 12)]
    return make_folder(tmp_path_factory.mktemp("x") / "my home lab", 12, segments, session_cfg)


@pytest.fixture(scope="module")
def long(tmp_path_factory, session_cfg):
    return make_folder(tmp_path_factory.mktemp("y") / "long", 180, [S(ONE, 0, 180), S(TWO, 0, 180)], session_cfg)


class Project:
    def __init__(self, path):
        self.root = etree.parse(str(path)).getroot()
        self.byid = {e.get("id"): e for e in self.root if e.get("id")}
        main = self.byid[self.root.findall("tractor")[-1].find("track").get("producer")]
        self.sequence = main
        names = ["black", "A3", "A2", "A1", "V1", "V2"]
        self.tracks = {n: self.byid[t.get("producer")] for n, t in zip(names, main.findall("track"))}

    def prop(self, e, name):
        return e.findtext(f"property[@name='{name}']")

    def clips(self, track):
        """(start frame, length, resource, entry) of everything on a track."""
        at, out = 0, []
        for e in self.byid[self.tracks[track].find("track").get("producer")]:
            if e.tag == "blank":
                at += frames(e.get("length"))
            elif e.tag == "entry":
                n = frames(e.get("out")) - frames(e.get("in")) + 1
                out.append((at, n, self.prop(self.byid[e.get("producer")], "resource"), e))
                at += n
        return out

    def length(self, track):
        start, n, *_ = self.clips(track)[-1]
        return start + n

    def guides(self):
        return {g["pos"]: g["comment"] for g in
                json.loads(self.prop(self.sequence, "kdenlive:sequenceproperties.guides"))}


KEPT = (2 + 4 + 1 + 1) * 30 + (3 + 7) * 30


def test_project_is_named_after_the_folder(short):
    folder, path = short
    assert path == folder / "my home lab-edit.kdenlive"


def test_timeline_length_equals_kept_plus_sped(short):
    p = Project(short[1])
    assert frames(p.sequence.get("out")) + 1 == KEPT
    assert p.length("V1") == p.length("A1") == p.length("A2") == KEPT


def test_sound_and_picture_pieces_line_up(short):
    p = Project(short[1])
    shape = [[c[:2] for c in p.clips(t)] for t in ("V1", "A1", "A2")]
    assert shape[0] == shape[1] == shape[2] == [(0, 60), (60, 120), (180, 30), (210, 30), (240, 90), (330, 210)]
    assert [frames(c[3].get("in")) for c in p.clips("V1")] == [0, 120, 80, 330, 0, 150]


def test_sped_pieces_use_timewarp_like_the_reference(short):
    p = Project(short[1])
    for track in ("V1", "A1", "A2"):
        warp = p.byid[p.clips(track)[2][3].get("producer")]
        assert p.prop(warp, "mlt_service") == "timewarp" and p.prop(warp, "warp_speed") == "3"
        assert p.prop(warp, "resource") == "3:" + p.prop(warp, "warp_resource")
        assert p.prop(warp, "length") == "120"


def test_resource_paths_absolute_and_exist(short):
    p = Project(short[1])
    paths = {p.prop(e, "warp_resource") or p.prop(e, "resource") for e in p.root.iter("chain", "producer")} - {"black"}
    assert paths and all(Path(x).is_absolute() and Path(x).exists() for x in paths)
    assert any("my home lab" in x for x in paths)


def test_guides_at_capture_starts_and_flags(short):
    assert Project(short[1]).guides() == {
        0: f"Capture 1: {ONE}", 240: f"Capture 2: {TWO}", 330: "Check: repeated take"}


def test_two_guides_on_one_frame_are_joined(tmp_path, cfg):
    _, path = make_folder(tmp_path / "j", 4, [S(ONE, 0, 4), S(TWO, 0, 1, "cut", 1, "filler", True), S(TWO, 1, 4)], cfg)
    assert Project(path).guides()[120] == f"Capture 2: {TWO} | Check: filler"


def test_original_audio_track_muted(short):
    p = Project(short[1])
    assert {t.get("hide") for t in p.tracks["A2"].findall("track")} == {"both"}
    assert {t.get("hide") for t in p.tracks["A1"].findall("track")} == {"video"}
    assert "-30fps.mp4" in p.clips("A2")[0][2] and "-voice-loud.wav" in p.clips("A1")[0][2]


def test_icon_and_subscribe_at_overlay_times(long, cfg):
    p = Project(long[1])
    icon, subscribe = p.clips("V2")
    assert (icon[0], icon[1], icon[2]) == (9000, 180, str(cfg.icon))
    assert (subscribe[0], subscribe[2]) == (10350, str(cfg.subscribe))
    rect = lambda clip: clip[3].findtext("filter/property[@name='rect']")
    assert rect(icon) == "00:00:00.000=-275 758 939 287 1.000000"
    assert rect(subscribe) == "00:00:00.000=757 578 1472 755 1.000000"
    effects = lambda clip: [p.prop(f, "kdenlive_id") for f in clip[3].findall("filter")]
    assert effects(icon) == ["qtblend", "fade_from_black", "fade_to_black"]
    assert effects(subscribe) == ["chroma", "qtblend"]


def test_no_overlays_when_short(short):
    assert Project(short[1]).clips("V2") == []


def test_subscribe_sound_is_quiet_and_under_its_picture(long, cfg):
    p = Project(long[1])
    (sound,) = p.clips("A3")
    picture = p.clips("V2")[1]
    assert sound[:3] == picture[:3]
    assert sound[3].findtext("filter/property[@name='level']") == "00:00:00.000=-20"
    assert p.prop(p.byid[sound[3].get("producer")], "set.test_audio") == "0"
    groups = json.loads(p.prop(p.sequence, "kdenlive:sequenceproperties.groups"))
    assert {"children": [{"data": f"{t}:{picture[0]}:-1", "leaf": "clip", "type": "Leaf"} for t in (0, 4)],
            "type": "AVSplit"} in groups


def test_no_music_is_added(short):
    assert Project(short[1]).clips("A3") == []


def test_profile_1080p30(short):
    a, b = (etree.parse(str(p)).getroot().find("profile").attrib for p in (short[1], REFERENCE))
    assert dict(a) == dict(b)
    assert (a["width"], a["height"], a["frame_rate_num"], a["colorspace"]) == ("1920", "1080", "30", "709")


def test_root_attributes_match_reference(short):
    a, b = (dict(etree.parse(str(p)).getroot().attrib) for p in (short[1], REFERENCE))
    assert a.pop("root") == str(short[0])
    b.pop("root")
    assert a == b


def test_ids_are_unique_and_references_resolve(short):
    p = Project(short[1])
    ids = [e.get("id") for e in p.root.iter() if e.get("id")]
    assert len(ids) == len(set(ids))
    used = {e.get("producer") for e in p.root.iter("entry", "track")}
    assert used <= set(ids)
    seen = set()  # MLT reads top to bottom, so everything must be defined before it is used
    for e in p.root:
        assert {c.get("producer") for c in e.iter("entry", "track")} <= seen
        seen.add(e.get("id"))


def test_bin_lists_every_file_once(short):
    p = Project(short[1])
    entries = [p.byid[e.get("producer")] for e in p.byid["main_bin"].findall("entry")]
    files = [p.prop(e, "resource") for e in entries[1:]]
    assert len(files) == len(set(files)) == 4  # two videos, two voices
    used = {p.prop(e, "kdenlive:id") for t in ("A2", "A1", "V1") for *_, e in p.clips(t)}
    assert used == {p.prop(e, "kdenlive:id") for e in entries[1:]}


def test_groups_point_at_real_clips(short):
    p = Project(short[1])
    starts = {f"{i}:{c[0]}:-1" for i, t in enumerate(("A3", "A2", "A1", "V1")) for c in p.clips(t)}
    groups = json.loads(p.prop(p.sequence, "kdenlive:sequenceproperties.groups"))

    def leaves(g):
        return [g["data"]] if g["type"] == "Leaf" else [x for c in g["children"] for x in leaves(c)]
    assert len(groups) == 6 and all(len(leaves(g)) == 3 and set(leaves(g)) <= starts for g in groups)


def test_neighbouring_keeps_become_one_piece(tmp_path, cfg):
    _, path = make_folder(tmp_path / "k", 4, [S(ONE, 0, 1), S(ONE, 1, 2, reason="un-cut"), S(ONE, 2, 4), S(TWO, 0, 4)], cfg)
    assert [c[:2] for c in Project(path).clips("V1")] == [(0, 120), (120, 120)]


@pytest.mark.parametrize("segments, message", [
    ([S("gone.mp4", 0, 1)], "gone.mp4"),
    ([S(ONE, 0, 3), S(ONE, 2, 4)], "overlap"),
    ([S(ONE, 0, 4, "cut")], "nothing"),
])
def test_build_explains_bad_edit_lists(tmp_path, cfg, segments, message):
    with pytest.raises(ValueError, match=message):
        make_folder(tmp_path / "b", 4, segments, cfg)


def test_rebuild_keeps_the_previous_project(tmp_path, cfg):
    folder, path = make_folder(tmp_path / "r", 4, [S(ONE, 0, 4)], cfg)
    path.write_text("hand edits")
    build(folder, cfg)
    backups = list(work_dir(folder).glob("r-edit-*.kdenlive"))
    assert [b.read_text() for b in backups] == ["hand edits"]


def test_no_storage_folder_is_named(short):
    # Kdenlive 26.08.3 asks for a new location if the named folder does not exist; without it, its cache is used
    p = Project(short[1])
    assert p.prop(p.byid["main_bin"], "kdenlive:docproperties.storagefolder") is None


def test_a_gap_in_the_edit_list_is_marked_and_reported(tmp_path, cfg):
    from kdenlive_autocut.report import report
    folder, path = make_folder(tmp_path / "g", 12, [S(ONE, 0, 3), S(ONE, 7, 9), S(TWO, 0, 12)], cfg)
    guides = Project(path).guides()
    assert guides[90] == "Check: missing from the edit list"
    assert "missing from the edit list" in guides[150]  # the end of the first recording
    assert "missing from the edit list x2 (7.0 s)" in report(folder)


def lengths(folder, video, audio):
    """Replace the first converted file with one whose picture and sound differ in length."""
    stem = work_dir(folder) / Path(ONE).stem
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=160x90:r=30:d={video}",
                    "-f", "lavfi", "-i", f"sine=d={audio}", "-pix_fmt", "yuv420p", "-c:a", "aac", f"{stem}-30fps.mp4"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={max(video, audio)}:r=48000",
                    f"{stem}-voice-clean.wav"], check=True)


@pytest.mark.parametrize("video, audio", [(8, 10), (10, 8)])
def test_sound_and_picture_stay_together_when_lengths_differ(tmp_path, cfg, video, audio):
    segments = [S(ONE, 0, 5), S(ONE, 5, 6, "cut", 1, "silence"), S(ONE, 6, 10), S(TWO, 0, 10)]
    folder, _ = make_folder(tmp_path / "d", 10, segments, cfg)
    lengths(folder, video, audio)
    p = Project(build(folder, cfg))
    for track in ("V1", "A1", "A2"):
        last = [c for c in p.clips(track) if c[0] == 150][0]
        assert frames(last[3].get("in")) == 180  # 6 s in, on every track
    assert p.clips("V1")[1][1] == p.clips("A1")[1][1] == (video - 6) * 30
    second = {t: [c[0] for c in p.clips(t)][-1] for t in ("V1", "A1", "A2")}
    assert len(set(second.values())) == 1  # the next recording still lines up


def test_sound_past_the_end_of_the_picture_is_marked(tmp_path, cfg):
    folder, _ = make_folder(tmp_path / "e", 10, [S(ONE, 0, 10), S(TWO, 0, 10)], cfg)
    lengths(folder, 8, 10)
    assert "sound goes on after the picture ends" in " ".join(Project(build(folder, cfg)).guides().values())


def test_recordings_follow_the_order_of_the_edit_list(tmp_path, cfg):
    from kdenlive_autocut.report import report
    folder, path = make_folder(tmp_path / "o", 10, [S(TWO, 0, 4), S(ONE, 0, 2)], cfg)
    guides = Project(path).guides()
    assert guides[0] == f"Capture 1: {TWO}"
    assert f"Capture 2: {ONE}" in guides[120]
    text = report(folder)
    assert text.index(f"1. {TWO}") < text.index(f"2. {ONE}")


@pytest.mark.parametrize("start, end, speed", [(1490.37, 1538.53, 9), (1725.5, 1797.6, 13), (665.7, 758.94, 16), (8, 11, 3)])
def test_a_fast_part_never_reaches_into_the_words_around_it(start, end, speed):
    from kdenlive_autocut.kdenlive import warped
    a, b = round(start * 30), round(end * 30)
    first, length = warped(a, b, speed)
    assert first * speed >= a and (first + length) * speed <= b
    assert b - a - length * speed < 2 * speed


def test_a_see_through_subscribe_animation_plays_as_it_is(tmp_path, cfg):
    """One with its own transparency (such as a cartoon running across) needs no green key and fills the frame."""
    clear = tmp_path / "run.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red@0.0:s=1920x1080:r=30:d=6,format=argb",
                    "-f", "lavfi", "-i", "sine=f=500:d=6", "-c:v", "qtrle", "-pix_fmt", "argb", "-c:a", "pcm_s16le",
                    "-shortest", str(clear)], check=True)
    _, path = make_folder(tmp_path / "a", 180, [S(ONE, 0, 180), S(TWO, 0, 180)], replace(cfg, subscribe=clear))
    p = Project(path)
    subscribe = next(c for c in p.clips("V2") if c[2] == str(clear))
    assert subscribe[0] == 10350
    assert [p.prop(f, "kdenlive_id") for f in subscribe[3].findall("filter")] == []  # no green key, no shrinking
    assert len(p.clips("A3")) == 1  # its sound is still there, at the subscribe volume


def test_the_end_screen_goes_at_the_very_end(tmp_path, cfg):
    end = tmp_path / "end.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1920x1080:r=30:d=15",
                    "-f", "lavfi", "-i", "sine=f=300:d=15", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(end)], check=True)
    segments = [S(ONE, 0, 12), S(TWO, 0, 12)]
    _, path = make_folder(tmp_path / "a", 12, segments, replace(cfg, end_screen=end))
    p = Project(path)
    at, n, resource, _ = p.clips("V1")[-1]
    assert resource == str(end) and at == 24 * 30 and n == 15 * 30
    assert p.clips("A3")[-1][:3] == (at, n, str(end))  # its sound plays too
    assert p.clips("V1")[-2][2] != str(end)
    _, again = make_folder(tmp_path / "b", 12, segments, cfg)  # none set: none added
    assert all(c[2] != str(end) for c in Project(again).clips("V1"))
