"""Editing a finished render again: its voice is rebuilt from the original recordings, so it is cleaned only once."""
import wave

import numpy as np
from kdenlive_autocut import revoice


def write_wav(path, x, rate=48000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


PROJECT = """<?xml version='1.0' encoding='utf-8'?>
<mlt LC_NUMERIC="C" producer="main_bin" version="7.43.0">
 <chain id="chain1"><property name="resource">.kdenlive_autocut/a b-voice-loud.wav</property></chain>
 <chain id="chain2"><property name="resource">3:.kdenlive_autocut/c-voice-loud.wav</property>
  <property name="warp_resource">.kdenlive_autocut/c-voice-loud.wav</property></chain>
 <chain id="chain3"><property name="resource">.kdenlive_autocut/a b-30fps.mp4</property></chain>
</mlt>
"""


def make_render(tmp_path, raws=("a b", "c")):
    (tmp_path / ".kdenlive_autocut").mkdir()
    for name in raws:
        write_wav(tmp_path / ".kdenlive_autocut" / f"{name}-voice-raw.wav", np.zeros(4800))
    (tmp_path / "Edit.kdenlive").write_text(PROJECT)
    video = tmp_path / "Edit.mp4"
    video.write_bytes(b"")
    return video


def test_finds_the_project_and_the_raw_voice_of_every_recording(tmp_path):
    video = make_render(tmp_path)
    project, raws, missing = revoice.source_of(video)
    assert project == tmp_path / "Edit.kdenlive" and not missing
    assert raws == {".kdenlive_autocut/a b-voice-loud.wav": tmp_path / ".kdenlive_autocut" / "a b-voice-raw.wav",
                    ".kdenlive_autocut/c-voice-loud.wav": tmp_path / ".kdenlive_autocut" / "c-voice-raw.wav"}


def test_follows_a_link_to_the_render(tmp_path):
    video = make_render(tmp_path)
    elsewhere = tmp_path / "review"
    elsewhere.mkdir()
    (elsewhere / "Edit 2026-12-18 13-38-00.mp4").symlink_to(video)
    assert revoice.source_of(elsewhere / "Edit 2026-12-18 13-38-00.mp4")[0] == tmp_path / "Edit.kdenlive"


def test_reports_recordings_whose_raw_voice_is_gone(tmp_path):
    video = make_render(tmp_path, raws=("a b",))
    _, raws, missing = revoice.source_of(video)
    assert missing == [tmp_path / ".kdenlive_autocut" / "c-voice-raw.wav"]


def test_a_plain_recording_has_no_source(tmp_path):
    video = tmp_path / "2026-12-12 13-00-00.mp4"
    video.write_bytes(b"")
    assert revoice.source_of(video) == (None, {}, [])


def test_project_copy_plays_the_raw_voices(tmp_path):
    video = make_render(tmp_path)
    project, raws, _ = revoice.source_of(video)
    text = revoice.raw_voice_project(project, raws)
    assert "voice-loud" not in text
    assert f'>3:{tmp_path}/.kdenlive_autocut/c-voice-raw.wav<' in text
    assert f'root="{tmp_path}"' in text


def test_offset_between_render_and_rebuilt_voice(tmp_path):
    rng = np.random.default_rng(3)
    rate = 8000
    words = np.repeat(rng.random(400) > .5, rate // 20) * rng.standard_normal(400 * rate // 20) * .3
    late = np.concatenate([np.zeros(280), words])[:len(words)]   # the render plays it 35 ms later
    offset, match = revoice.offset(words, late, rate)
    assert abs(offset - 0.035) < 0.002 and match > .8
    _, match = revoice.offset(words, rng.standard_normal(len(words)) * .3, rate)
    assert match < .5


def test_extract_voice_uses_the_rebuilt_voice_of_a_render(tmp_path, cfg, monkeypatch):
    from conftest import make_capture
    from kdenlive_autocut.audio import extract_voice
    from kdenlive_autocut.media import discover
    make_capture(tmp_path, "2026-12-12 13-00-00.mp4", 2)
    cap = discover(tmp_path)[0]
    calls = []

    def fake(c, out, work):
        calls.append(c.path)
        write_wav(out, np.full(48000 * 2, .1))
        return True
    monkeypatch.setattr(revoice, "rebuild", fake)
    out = extract_voice(cap, cfg)
    assert calls == [cap.path] and out.name == "2026-12-12 13-00-00-voice-raw.wav"
    with wave.open(str(out)) as w:
        assert abs(np.frombuffer(w.readframes(10), "<i2")[0] / 32767 - .1) < .01
