import json
import os
from pathlib import Path

import pytest
from conftest import make_capture
from kdenlive_autocut import cli
from kdenlive_autocut.cuts import read_edl, write_edl
from kdenlive_autocut.media import work_dir
from kdenlive_autocut.report import report
from kdenlive_autocut.types import Segment as S
from kdenlive_autocut.types import Word

NAME = "2026-12-12 13-00-00.mp4"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """One 6 s capture; the transcriber is replaced because it needs the GPU server."""
    folder = tmp_path / "my lab"
    folder.mkdir()
    make_capture(folder, NAME, 6, size="320x180")

    def fake_transcribe(wav, cfg):
        out = wav.with_name(wav.name.replace("-voice-clean.wav", "-words.json"))
        if not out.exists():  # like the real one, leaves a fresh transcript alone
            out.write_text(json.dumps({"words": []}))
        return [Word("hello", 0, 2.0), Word("um", 2.5, 2.9, "filler"), Word("there", 3.4, 6.0)]
    monkeypatch.setattr(cli, "transcribe", fake_transcribe)
    monkeypatch.setattr(cli, "listen", lambda wav, spans, cfg: [])
    return folder


def test_run_stops_before_build_and_writes_edl(folder, capsys):
    (folder / "finished.mp4").write_bytes(b"x")
    assert cli.main(["run", str(folder)]) == 0
    assert [s.action for s in read_edl(work_dir(folder) / "edl.json")] == ["keep", "cut", "keep"]
    assert not list(folder.glob("*.kdenlive"))
    out = capsys.readouterr().out
    assert f"1. {NAME}" in out and "finished.mp4" in out and "edl.json" in out


def test_run_again_keeps_an_adjusted_edit_list(folder):
    cli.main(["run", str(folder)])
    edl = work_dir(folder) / "edl.json"
    write_edl(edl, [S(NAME, 0, 6)])
    cli.main(["run", str(folder)])
    assert len(read_edl(edl)) == 1


def test_a_new_recording_makes_a_new_edit_list_and_keeps_the_old(folder):
    cli.main(["run", str(folder)])
    edl = work_dir(folder) / "edl.json"
    write_edl(edl, [S(NAME, 0, 6)])
    os.utime(edl, (1.7e9, 1.7e9))
    make_capture(folder, "2026-12-12 14-00-00.mp4", 6, size="320x180")
    cli.main(["run", str(folder)])
    assert {s.capture for s in read_edl(edl)} == {NAME, "2026-12-12 14-00-00.mp4"}
    (old,) = work_dir(folder).glob("edl-*.json")
    assert len(read_edl(old)) == 1


def test_step_reruns_only_named_step(folder):
    cli.main(["run", str(folder)])
    work = work_dir(folder)
    before = {p.name: p.stat().st_mtime_ns for p in work.iterdir()}
    assert cli.main(["step", "activity", str(folder)]) == 0
    changed = {p.name for p in work.iterdir() if p.stat().st_mtime_ns != before.get(p.name)}
    assert changed == {"2026-12-12 13-00-00-activity.json"}


def test_build_writes_project_and_prints_report(folder, capsys):
    cli.main(["run", str(folder)])
    capsys.readouterr()
    assert cli.main(["build", str(folder)]) == 0
    out = capsys.readouterr().out
    assert str(folder / "my lab-edit.kdenlive") in out and "0:06 -> 0:05" in out


def test_mistakes_are_explained_without_a_traceback(tmp_path, capsys):
    assert cli.main(["run", str(tmp_path)]) == 1
    assert "no recordings" in capsys.readouterr().err
    assert cli.main(["run", str(tmp_path / "nope")]) == 1
    assert "not a folder" in capsys.readouterr().err


def test_build_before_run_is_explained(folder, capsys):
    assert cli.main(["build", str(folder)]) == 1
    assert "run" in capsys.readouterr().err


def test_report_format(folder):
    cli.main(["run", str(folder)])
    write_edl(work_dir(folder) / "edl.json", [
        S(NAME, 0, 1), S(NAME, 1, 2, "cut", 1, "filler", True), S(NAME, 2, 2.3), S(NAME, 2.3, 3, "cut", 1, "silence"),
        S(NAME, 3, 6, "speed", 3, "wait")])
    assert report(folder) == f"""\
Total: 0:06 -> 0:02 (0:04 shorter)

1. {NAME}: 0:06 -> 0:02
   cut: filler x1 (1.0 s), silence x1 (0.7 s)
   sped up: 0:03 at 3x (0:03 becomes 0:01), at 0:01 in the project

Check these places in the project (red guides):
   0:01  filler"""


def test_report_says_when_nothing_needs_checking(folder):
    cli.main(["run", str(folder)])
    write_edl(work_dir(folder) / "edl.json", [S(NAME, 0, 6)])
    assert report(folder).endswith("No places are marked for checking.")


def test_a_frozen_picture_is_reported(folder, capsys, monkeypatch):
    from kdenlive_autocut.activity import Activity

    def measured(whole, local):
        def fake(video, cfg):  # like the real one, leaves its file behind
            (work_dir(folder) / f"{Path(NAME).stem}-activity.json").write_text("{}")
            return Activity(whole, local)
        return fake

    monkeypatch.setattr(cli, "activity", measured([0.0, 5.0] + [0.01] * 398, [0.0, 90.0] + [0.2] * 398))
    cli.main(["run", str(folder)])
    assert f"WARNING: the picture of {NAME} stands still from 0:01 to the end" in capsys.readouterr().out
    monkeypatch.setattr(cli, "activity", measured([1.0] * 400, [30.0] * 400))
    cli.main(["run", str(folder)])
    assert "WARNING" not in capsys.readouterr().out


# --- lean mode ------------------------------------------------------------------------------------

def words_file(folder, words):
    (work_dir(folder) / f"{Path(NAME).stem}-words.json").write_text(json.dumps(
        {"words": [{"text": t, "start": a, "end": b, "kind": "word"} for t, a, b in words]}))


def test_review_lists_only_what_needs_a_decision_with_the_words_around_it(folder, capsys):
    cli.main(["run", str(folder)])
    words_file(folder, [("so", 0.1, 0.4), ("next", 0.5, 0.9), ("we", 1.1, 1.3), ("so", 1.5, 1.7),
                        ("next", 1.8, 2.0), ("we", 2.1, 2.3), ("run", 2.4, 2.8), ("it", 2.9, 3.1)])
    write_edl(work_dir(folder) / "edl.json", [
        S(NAME, 0, 1.4, "cut", 1, "repeated take", True), S(NAME, 1.4, 3.2, chapter="Tests"),
        S(NAME, 3.2, 4, "cut", 1, "silence"), S(NAME, 4, 6, "speed", 3, "wait")])
    capsys.readouterr()
    assert cli.main(["review", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "repeated take" in out and "[so next we]" in out and "so next we run" in out
    assert "silence" not in out and "wait" not in out  # routine cuts are not listed
    assert "Tests" in out  # the chapter outline


def test_lean_build_prints_a_short_report(folder, capsys):
    cli.main(["run", str(folder)])
    write_edl(work_dir(folder) / "edl.json", [
        S(NAME, 0, 1), S(NAME, 1, 2, "cut", 1, "filler", True), S(NAME, 2, 3), S(NAME, 3, 6, "speed", 3, "wait")])
    capsys.readouterr()
    assert cli.main(["build", str(folder), "--lean"]) == 0
    out = capsys.readouterr().out
    assert "Total: 0:06" in out and "1 place to check" in out and "sped up" not in out
    assert len(out.strip().splitlines()) <= 6


def test_lean_can_be_the_default_in_the_config(folder, capsys, monkeypatch):
    from dataclasses import replace
    from kdenlive_autocut.config import load_config
    monkeypatch.setattr(cli, "load_config", lambda: replace(load_config(), lean=True))
    cli.main(["run", str(folder)])
    out = capsys.readouterr().out
    assert "Total: 0:06" in out and f"1. {NAME}: 0:06 ->" not in out  # no per-recording detail


def test_captions_command_writes_a_srt_beside_the_video(tmp_path, monkeypatch, capsys):
    from kdenlive_autocut import captions
    from kdenlive_autocut.cli import main
    from kdenlive_autocut.types import Word
    video = tmp_path / "Ren-x.mp4"
    video.write_bytes(b"")
    monkeypatch.setattr(captions, "render_words", lambda *a, **k: [Word("hello", 1, 1.5), Word("there.", 1.6, 2)])
    assert main(["captions", str(video)]) == 0
    assert "hello there." in (tmp_path / "Ren-x.srt").read_text()
    assert main(["pack", str(tmp_path / "missing.mp4")]) == 1
