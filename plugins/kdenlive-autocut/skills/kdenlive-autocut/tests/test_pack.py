import subprocess
from dataclasses import replace

import numpy as np
import pytest

from kdenlive_autocut import captions, pack
from kdenlive_autocut.config import load_config
from kdenlive_autocut.types import Word


def test_thumbnail_text_comes_from_the_title():
    assert pack.thumb_text("Ubuntu Ran Local AI 30% Faster: Except Once") == ("UBUNTU RAN LOCAL AI 30%", "EXCEPT ONCE")
    assert pack.thumb_text("Start a Home Lab") == ("START A HOME LAB", "")


def test_good_frames_are_detailed_and_spread_out():
    flat = np.full((1, 90, 160, 3), 120, np.float32)
    rng = np.random.default_rng(1)
    busy = rng.uniform(40, 220, (1, 90, 160, 3)).astype(np.float32)
    dark = rng.uniform(0, 20, (1, 90, 160, 3)).astype(np.float32)
    scores = pack.frame_scores(np.concatenate([flat, busy, dark]))
    assert scores[1] > scores[0] and scores[2] == 0
    scores = np.zeros(100)
    scores[[10, 11, 12, 50, 51, 90, 99]] = [9, 8, 7, 6, 5, 4, 10]
    times = pack.pick_frames(scores, 4.0, 3, 400.0, stop=380.0)
    assert times == [40.0, 200.0, 360.0]  # not three side by side, nothing over the end screen at 380 s


def test_users_text_keeps_its_words_and_gets_new_chapters(tmp_path):
    mine = tmp_path / "mine.md"
    mine.write_text("# Title\n\nMy description.\n\n0:00 Old start\n1:00 Old middle\n\n#tags here\n")
    text = pack.youtube_text("x", mine, ["0:00 Intro", "2:10 Install"])
    assert "My description." in text and "#tags here" in text
    assert "0:00 Intro\n2:10 Install" in text and "Old middle" not in text
    assert "## Titles" in pack.youtube_text("x", None, [])


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    out = tmp_path_factory.mktemp("v") / "Ren-my-video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=60",
                    "-f", "lavfi", "-i", "sine=f=440:d=60", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def test_the_pack_has_everything_for_youtube(video, monkeypatch):
    cfg = replace(load_config(local=None), names=["Ollama"], sounds_like={}, thumbnails=3)
    words = [Word(t, 6 + n * 0.5, 6.4 + n * 0.5) for n, t in enumerate("now we install olama on this box.".split())]
    monkeypatch.setattr(captions, "render_words", lambda *a, **k: words)
    folder, notes, times, report = pack.make_pack(video, cfg, title="Local AI: Faster Than Windows", ocr=False)
    assert folder.name == "my-video-upload"
    names = {p.name for p in folder.iterdir()}
    assert {"video.mp4", "captions.srt", "youtube.md", "said.txt", "thumbnail-1.jpg", "thumbnail-2.jpg",
            "thumbnail-3.jpg", "thumbnails.jpg", "check.txt", "UPLOAD.txt"} <= names
    assert (folder / "video.mp4").resolve() == video
    assert "install Ollama on this box." in (folder / "captions.srt").read_text()
    assert "Result:" in (folder / "check.txt").read_text()
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(folder / "thumbnail-1.jpg")], capture_output=True, text=True).stdout
    assert size.strip() == "1280,720"
    assert len(times) == 3


def test_no_thumbnail_where_something_is_shown_over_the_video(tmp_path):
    project = tmp_path / "p.kdenlive"
    project.write_text("""<mlt><profile frame_rate_num="30" frame_rate_den="1"/>
<producer id="a"><property name="resource">/x/.kdenlive_autocut/rec-30fps.mp4</property></producer>
<producer id="b"><property name="resource">/x/dog-subscribe.mov</property></producer>
<playlist id="p1"><entry producer="a" in="0" out="2999"/></playlist>
<playlist id="p2"><blank length="600"/><entry producer="b" in="0" out="299"/></playlist></mlt>""")
    assert pack.overlay_spans(project) == [(20.0, 30.0)]


def test_no_thumbnail_while_a_button_pops_up_in_the_corner():
    rng = np.random.default_rng(2)
    screen = rng.uniform(40, 220, (90, 160)).astype(np.float32)
    frames = np.stack([screen.copy() for _ in range(9)])
    frames[4, 70:, 100:] = 255  # a white button for one frame
    frames = np.repeat(frames[..., None], 3, axis=3)
    scores = pack.frame_scores(frames)
    assert scores[4] == 0 and all(scores[i] > 0 for i in (2, 3, 5, 6))
