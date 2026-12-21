import json

import pytest
from conftest import make_capture
from kdenlive_autocut.activity import Activity, activity
from kdenlive_autocut.cuts import propose, read_edl, write_edl
from kdenlive_autocut.types import Segment, Word

STILL, BUSY = 0.0, 5.0


def act(duration, *busy, small=()):
    """2 samples a second; BUSY inside the given (start, end) ranges, small changes inside `small`."""
    def level(ranges):
        return [BUSY if any(a <= i / 2 <= b for a, b in ranges) else STILL for i in range(int(duration * 2))]
    return Activity(level(busy), level(small))


def talk(start, end, text="word"):
    """Back-to-back half-second words filling start..end."""
    n = round((end - start) * 2)
    return [Word(f"{text}{start + i / 2}", start + i / 2, start + (i + 1) / 2) for i in range(n)]


def changes(segs):
    return [(s.action, round(s.start, 2), round(s.end, 2)) for s in segs if s.action != "keep"]


def screen(path, change):
    """A 10 s, 1280x720 dark screen where change(half_second, cell) fills one 16x32 character cell."""
    import subprocess

    import numpy as np
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "1280x720", "-r", "10",
                             "-i", "-", "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
    for i in range(100):
        frame = np.full((720, 1280), 30, np.uint8)
        change(i / 10, frame[400:432, 100:116])
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0
    return path


def counter(t, cell):
    import numpy as np
    cell[:] = np.kron(np.random.default_rng(int(t * 2)).integers(0, 2, (8, 4)), np.ones((4, 4))) * 200 + 30


def cursor(t, cell):
    if t % 1.2 < 0.6:
        cell[:] = 230


def test_activity_static_vs_moving(tmp_path, cfg):
    moving = make_capture(tmp_path, "a b-30fps.mp4", 4)
    m = activity(moving, cfg)
    s = activity(screen(tmp_path / "static-30fps.mp4", lambda t, cell: None), cfg)
    assert 7 <= len(m.whole) == len(m.local) <= 9
    assert max(s.whole) < cfg.still_threshold < min(m.whole[1:])
    assert activity(moving, cfg) == m  # read back from a b-activity.json
    assert (tmp_path / "a b-activity.json").exists()


def test_a_tiny_counter_is_activity_but_a_blinking_cursor_is_not(tmp_path, cfg):
    count = activity(screen(tmp_path / "counter-30fps.mp4", counter), cfg)
    blink = activity(screen(tmp_path / "blink-30fps.mp4", cursor), cfg)
    assert max(count.whole) < cfg.still_threshold  # too small for the whole-screen measure
    assert min(count.local[4:]) > cfg.small_change
    assert max(blink.local[4:]) < cfg.small_change


def test_long_pause_with_a_small_change_is_a_wait(cfg):
    words = talk(0, 2) + talk(22, 24)
    segs = propose(words, act(24, small=[(10, 10)]), 24.0, cfg)
    assert changes(segs) == [("speed", 2.15, 21.85)]
    assert changes(propose(talk(0, 2) + talk(7, 9), act(9, small=[(4, 4)]), 9.0, cfg)) == [("speed", 2.15, 6.85)]


def test_short_pause_with_only_pointer_movement_is_trimmed(cfg):
    segs = propose(talk(0, 2) + talk(3.5, 5), act(5, small=[(2, 4)]), 5.0, cfg)
    assert changes(segs) == [("cut", 2.15, 3.35)]


def test_missing_activity_is_never_taken_for_stillness(cfg):
    segs = propose(talk(0, 2) + talk(15, 17), act(4), 17.0, cfg)
    assert changes(segs) == [("speed", 2.15, 14.85)]


def test_sound_without_words_beside_an_um_is_flagged(cfg):
    words = talk(0, 1) + [Word("um", 2.0, 2.3, "filler"), Word("um", 5.0, 5.3, "filler")] + talk(6, 8)
    cuts = [s for s in propose(words, act(8), 8.0, cfg, unheard=[(3.0, 4.5)]) if s.action == "cut"]
    assert cuts and all(s.flag and s.reason == "sound without words" for s in cuts if s.start < 4.5 and s.end > 3)


def test_cuts_filler_removed_with_pad(cfg):
    words = [Word("so", 0, 1.0), Word("um", 1.1, 1.4, "filler"), Word("rsync", 1.5, 2.0)]
    segs = propose(words, act(2), 2.0, cfg)
    assert changes(segs) == [("cut", 1.08, 1.42)]
    assert segs[1].reason == "filler" and not segs[1].flag


def test_filler_close_to_its_neighbours_is_cut_up_to_them(cfg):
    words = [Word("so", 0, 1.0), Word("um", 1.04, 1.44, "filler"), Word("rsync", 1.5, 2.0)]
    segs = propose(words, act(2), 2.0, cfg)
    assert changes(segs) == [("cut", 1.04, 1.44)]
    assert not segs[1].flag


def test_filler_running_into_a_word_is_flagged(cfg):
    words = [Word("so", 0, 1.0), Word("um", 1.0, 1.4, "filler"), Word("rsync", 1.5, 2.0)]
    segs = propose(words, act(2), 2.0, cfg)
    assert changes(segs) == [("cut", 1.0, 1.42)]
    assert segs[1].flag


def test_removing_sound_without_words_is_flagged(cfg):
    words = talk(0, 2) + talk(5, 7)
    segs = propose(words, act(7), 7.0, cfg, unheard=[(3.0, 3.8)])
    assert changes(segs) == [("cut", 2.15, 4.85)]
    assert segs[1].flag and segs[1].reason == "sound without words"


def test_still_silence_shortened_to_0_3(cfg):
    words = talk(0, 2) + talk(5, 7)
    segs = propose(words, act(7), 7.0, cfg)
    assert changes(segs) == [("cut", 2.15, 4.85)]
    assert segs[1].reason == "silence"


def test_short_silence_untouched(cfg):
    assert changes(propose(talk(0, 2) + talk(2.5, 4), act(4), 4.0, cfg)) == []


def test_pause_between_words_is_shortened_even_when_the_screen_moves(cfg):
    """Like 0.9 to 2.4 s pauses in a real video, with a system monitor on screen."""
    segs = propose(talk(0, 2) + talk(4.4, 6), act(6, (0, 6)), 6.0, cfg)
    assert changes(segs) == [("cut", 2.15, 4.25)]
    assert segs[1].reason == "silence" and not segs[1].flag


def test_wait_with_screen_activity_is_sped_up_never_cut(cfg):
    segs = propose(talk(0, 2) + talk(5.5, 7), act(7, (3, 5)), 7.0, cfg)
    assert changes(segs) == [("speed", 2.15, 5.35)]
    assert segs[1].reason == "wait"


def test_active_silence_long_sped_up(cfg):
    words = talk(0, 2) + talk(22, 24)
    segs = propose(words, act(24, (4, 20)), 24.0, cfg)
    assert changes(segs) == [("speed", 2.15, 21.85)]
    assert segs[1].speed == 4.0 and segs[1].reason == "wait"  # 19.7 s in at most 6


def test_filler_next_to_active_wait_keeps_the_wait(cfg):
    words = talk(0, 2) + [Word("um", 2.2, 2.5, "filler")] + talk(8, 9)
    segs = propose(words, act(9, (4, 6)), 9.0, cfg)
    assert changes(segs) == [("cut", 2.08, 2.5), ("speed", 2.5, 7.85)]


def test_repeated_sentence_cuts_first_take_flagged(cfg):
    first = [Word(w, i / 2, i / 2 + 0.5) for i, w in enumerate("Now we will run rsnc.".split())]
    second = [Word(w, 3 + i / 2, 3.5 + i / 2) for i, w in enumerate("now we will run rsync.".split())]
    segs = propose(first + second, act(6), 5.5, cfg)
    assert changes(segs) == [("cut", 0, 2.85)] or changes(segs) == [("cut", 0, 2.92)]
    assert segs[0].reason == "repeated take" and segs[0].flag


def test_same_opening_far_apart_is_not_a_retake(cfg):
    first = [Word(w, i / 2, i / 2 + 0.5) for i, w in enumerate("Now we will run this.".split())]
    later = [Word(w, 30 + i / 2, 30.5 + i / 2) for i, w in enumerate("Now we will run that.".split())]
    segs = propose(first + later, act(33), 32.5, cfg)
    assert [s.reason for s in segs if s.action == "cut"] == ["silence"]


def test_no_speech_capture_kept_whole_with_waits_sped(cfg):
    segs = propose([], act(60, (10, 30)), 60.0, cfg)
    assert changes(segs) == [("speed", 0, 60)]
    assert segs[0].flag and segs[0].reason == "no speech found"
    short = propose([], act(2), 2.0, cfg)
    assert [(s.action, s.start, s.end) for s in short] == [("keep", 0, 2.0)]


def test_segments_cover_whole_capture(cfg):
    words = (talk(1, 4) + [Word("uh", 4.1, 4.3, "filler")] + talk(4.5, 6) + talk(9, 12)
             + [Word("um", 12.5, 12.9, "filler"), Word("[BREATH]", 13, 13.3, "breath")] + talk(30, 33))
    segs = propose(words, act(40, (15, 28)), 40.25, cfg, capture="a b.mp4")
    assert segs[0].start == 0 and segs[-1].end == 40.25
    assert all(a.end == b.start for a, b in zip(segs, segs[1:]))
    assert all(s.end > s.start for s in segs)
    assert {s.capture for s in segs} == {"a b.mp4"}
    assert {s.action for s in segs} == {"keep", "cut", "speed"}


def test_overlapping_and_overrunning_words_are_tolerated(cfg):
    words = [Word("a", 0, 1.2), Word("b", 1.0, 2.0), Word("c", 1.9, 99.0)]
    segs = propose(words, act(5), 5.0, cfg)
    assert segs[0].start == 0 and segs[-1].end == 5.0


def test_edl_roundtrip(tmp_path):
    segs = [Segment("a b.mp4", 0, 1.5), Segment("a b.mp4", 1.5, 20, "speed", 3.0, "wait", True)]
    path = tmp_path / "edl.json"
    write_edl(path, segs)
    assert read_edl(path) == segs


@pytest.mark.parametrize("bad, message", [
    ({"action": "delete"}, "action"), ({"end": 0.0}, "end"), ({"action": "speed", "speed": 0}, "speed"),
    ({"note": "hi"}, "note"), ({"start": "0:05"}, "start"),
])
def test_read_edl_rejects_mistakes(tmp_path, bad, message):
    seg = {"capture": "a.mp4", "start": 0.0, "end": 1.0, "action": "keep", "speed": 1.0, "reason": "", "flag": False}
    path = tmp_path / "edl.json"
    path.write_text(json.dumps({"segments": [seg | bad]}))
    with pytest.raises(ValueError, match=message):
        read_edl(path)


def test_read_edl_names_a_missing_field_and_broken_json(tmp_path):
    path = tmp_path / "edl.json"
    path.write_text('{"segments": [{"capture": "a.mp4", "start": 0}]}')
    with pytest.raises(ValueError, match="end"):
        read_edl(path)
    path.write_text('{"segments": [')
    with pytest.raises(ValueError, match="edl.json"):
        read_edl(path)


def test_a_noise_hidden_in_a_word_is_cut_and_flagged(cfg):
    words = talk(0, 1) + [Word("[UM]", 1.8, 2.1, "noise")] + talk(2.8, 5)
    (cut,) = [s for s in propose(words, act(5), 5.0, cfg) if s.action == "cut"]
    assert cut.start < 1.8 and cut.end > 2.1 and cut.flag and cut.reason == "noise inside a word"


@pytest.mark.parametrize("seconds, speed", [(10, 3), (18.3, 3), (30.3, 5), (93.5, 16), (300, 20)])
def test_long_waits_play_faster_so_none_takes_over_6_s(cfg, seconds, speed):
    """At 3x, 93 s waits in a real video still took half a minute. 20x is the most MLT promises."""
    end = 2 + seconds
    segs = propose(talk(0, 2) + [Word("after", end, end + 1)], act(end + 1, (2, end)), end + 1, cfg)
    (wait,) = [s for s in segs if s.action == "speed"]
    assert wait.speed == speed
    assert (wait.end - wait.start) / wait.speed < 6.001 or speed == 20
