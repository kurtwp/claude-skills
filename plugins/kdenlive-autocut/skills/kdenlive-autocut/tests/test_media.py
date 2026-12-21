import os

from conftest import make_capture
from kdenlive_autocut.media import discover, is_fresh, skipped_files, work_dir


def names(caps):
    return [c.path.name for c in caps]


def test_discover_orders_by_obs_timestamp(tmp_path):
    late = make_capture(tmp_path, "2026-12-12 13-06-27.mp4", 1)
    early = make_capture(tmp_path, "2026-12-12 09-30-00.mp4", 1)
    os.utime(early, (2e9, 2e9))  # modified last, recorded first
    caps = discover(tmp_path)
    assert names(caps) == [early.name, late.name]
    assert [c.order for c in caps] == [1, 2]


def test_discover_falls_back_to_mtime(tmp_path):
    b = make_capture(tmp_path, "b.mp4", 1)
    a = make_capture(tmp_path, "a.mp4", 1)
    os.utime(b, (1e9, 1e9))
    assert names(discover(tmp_path)) == ["b.mp4", "a.mp4"]


def test_discover_handles_spaces_in_names(tmp_path):
    folder = tmp_path / "my home lab"
    folder.mkdir()
    make_capture(folder, "2026-12-12 13-06-27.mp4", 2)
    (cap,) = discover(folder)
    assert cap.path == folder / "2026-12-12 13-06-27.mp4"
    assert abs(cap.duration - 2) < 0.1


def test_discover_counts_audio_streams(tmp_path):
    make_capture(tmp_path, "2026-12-12 13-00-00.mp4", 1, audio_streams=1)
    make_capture(tmp_path, "2026-12-12 14-00-00.mp4", 1, audio_streams=2)
    assert [c.audio_streams for c in discover(tmp_path)] == [1, 2]


def test_discover_ignores_work_dir(tmp_path):
    make_capture(tmp_path, "2026-12-12 13-00-00.mp4", 1)
    make_capture(work_dir(tmp_path), "2026-12-12 13-00-00-30fps.mp4", 1)
    assert names(discover(tmp_path)) == ["2026-12-12 13-00-00.mp4"]


def test_discover_skips_conversions_renders_and_remuxes(tmp_path):
    make_capture(tmp_path, "simplescreenrecorder-2026-06-20_15.39.08.mkv", 1)
    make_capture(tmp_path, "simplescreenrecorder-2026-06-20_15.39.08-30fps.mp4", 1)
    make_capture(tmp_path, "2026-12-12 13-00-00.mkv", 1)
    make_capture(tmp_path, "2026-12-12 13-00-00.mp4", 1)
    make_capture(tmp_path, "rsync-1522.mp4", 1)
    assert names(discover(tmp_path)) == [
        "simplescreenrecorder-2026-06-20_15.39.08.mkv",
        "2026-12-12 13-00-00.mp4",
    ]
    assert {p.name for p, _why in skipped_files(tmp_path)} == {
        "simplescreenrecorder-2026-06-20_15.39.08-30fps.mp4",
        "2026-12-12 13-00-00.mkv",
        "rsync-1522.mp4",
    }


def test_is_fresh(tmp_path):
    src, out = tmp_path / "in", tmp_path / "out"
    src.write_text("x")
    assert not is_fresh(out, src)
    out.write_text("")
    os.utime(src, (1e9, 1e9))
    assert not is_fresh(out, src)  # empty output is a failed run
    out.write_text("y")
    assert is_fresh(out, src)
    os.utime(src, (3e9, 3e9))
    assert not is_fresh(out, src)


def test_a_folder_edited_before_the_rename_keeps_its_work_folder(tmp_path):
    old = tmp_path / ".homelab_edit"
    old.mkdir()
    assert work_dir(tmp_path) == old
    assert not (tmp_path / ".kdenlive_autocut").exists()


def test_a_new_folder_gets_the_new_work_folder(tmp_path):
    assert work_dir(tmp_path) == tmp_path / ".kdenlive_autocut"
