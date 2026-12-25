import json
import subprocess
from dataclasses import replace

import pytest

from kdenlive_autocut import captions, vertical
from kdenlive_autocut.config import load_config
from kdenlive_autocut.types import Word


def talk(text, start, step=0.4):
    return [Word(t, start + n * step, start + n * step + 0.3) for n, t in enumerate(text.split())]


def sentences_at(start, count, text):
    out = []
    for n in range(count):
        out += talk(text, start + n * 4.0)
    return out


@pytest.fixture
def cfg():
    return replace(load_config(local=None), vertical_count=2, vertical_min=20.0, vertical_max=40.0)


def test_the_moments_with_results_are_chosen_and_kept_apart(cfg):
    words = (sentences_at(0, 30, "we click next and then we wait here.")
             + sentences_at(120, 10, "Ubuntu was 30 percent faster than Windows.")
             + sentences_at(300, 30, "and then we type the next thing in.")
             + sentences_at(500, 10, "the result surprised me, it works better.")
             + sentences_at(700, 10, "this one is also faster, wow."))
    found = vertical.propose(words, cfg, stop=650)
    assert len(found) == 2
    assert 110 <= found[0]["start"] < 160 and 490 <= found[1]["start"] < 540
    for f in found:
        assert cfg.vertical_min <= f["end"] - f["start"] <= cfg.vertical_max + 1
        assert f["title"] and f["why"].startswith("says")


def test_captions_come_a_few_words_at_a_time():
    timed = vertical.chunks(talk("so here is the Ollama result. And it works", 10), 10, 20)
    assert [t for _, _, t in timed] == ["so here is", "the Ollama", "result.", "And it works"]
    assert all(b > a for a, b, _ in timed) and timed[0][0] == 0


@pytest.fixture(scope="module")
def screen(tmp_path_factory):
    """A dark desktop with a 'terminal' of text lines on the left third."""
    out = tmp_path_factory.mktemp("s") / "Ren-demo.mp4"
    lines = ",".join(f"drawbox=x=200:y={150 + 40 * n}:w={300 + (n * 70) % 400}:h=14:color=white:t=fill"
                     for n in range(18))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x202020:s=1920x1080:r=30:d=40",
                    "-f", "lavfi", "-i", "sine=f=300:d=40", "-vf", lines, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def test_the_short_shows_where_the_text_is(screen):
    left, top, right, bottom = vertical.content_box(screen, 0, 20)
    assert 150 <= left <= 210 and right <= 960 and 100 <= top <= 160
    x, y, w, h = vertical.crop_for(screen, 0, 20)
    assert (w, h) == (1080, 1080) and x <= left and x + w >= right  # all of it, at full size


def test_shorts_are_vertical_with_the_listed_moments(screen, monkeypatch, cfg):
    words = talk("here is the faster result, it works.", 2) + talk("and that is all.", 12)
    monkeypatch.setattr(captions, "render_words", lambda *a, **k: words)
    folder = screen.with_name("demo-shorts")
    folder.mkdir()
    (folder / "shorts.json").write_text(json.dumps({"shorts": [{"start": 1, "end": 16, "title": "It works",
                                                                "crop": [0, 0, 1080, 1080]}]}))
    _, items = vertical.make_shorts(screen, cfg)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height:format=duration",
                                      "-of", "json", str(folder / "short-1.mp4")], capture_output=True, text=True).stdout)
    assert (info["streams"][0]["width"], info["streams"][0]["height"]) == (1080, 1920)
    assert abs(float(info["format"]["duration"]) - 15) < 0.3
    assert items[0]["title"] == "It works"
