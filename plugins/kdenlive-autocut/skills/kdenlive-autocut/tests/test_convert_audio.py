import os
import wave

import numpy as np
from conftest import make_capture
from kdenlive_autocut.audio import clean_voice, extract_voice
from kdenlive_autocut.convert import convert
from kdenlive_autocut.media import discover, probe


def one(tmp_path, **kw):
    make_capture(tmp_path, "2026-12-12 13-00-00.mp4", kw.pop("seconds", 2), **kw)
    return discover(tmp_path)[0]


def read_wav(path):
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (48000, 1, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768


def peak_hz(x):
    return np.argmax(np.abs(np.fft.rfft(x))) * 48000 / len(x)


def band_db(x, lo, hi):
    power = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / 48000)
    return 10 * np.log10(power[(f >= lo) & (f <= hi)].sum() + 1e-12)


def write_wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def test_convert_outputs_1080p_cfr_30(tmp_path, cfg):
    cap = one(tmp_path, audio_streams=2, size="2560x1440")
    out = convert(cap, cfg)
    info = probe(out)
    assert out == tmp_path / ".kdenlive_autocut" / "2026-12-12 13-00-00-30fps.mp4"
    assert (info["width"], info["height"], info["codec"]) == (1920, 1080, "h264")
    assert info["r_frame_rate"] == info["avg_frame_rate"] == "30/1"
    assert info["audio_streams"] == 2
    assert abs(info["duration"] - 2) < 0.1


def test_convert_falls_back_to_software(tmp_path, cfg):
    from dataclasses import replace
    out = convert(one(tmp_path), replace(cfg, vaapi_device="/dev/dri/nope"))
    assert probe(out)["codec"] == "h264"


def test_convert_skips_when_fresh(tmp_path, cfg):
    cap = one(tmp_path)
    out = convert(cap, cfg)
    before = out.stat().st_mtime_ns
    assert convert(cap, cfg) == out
    assert out.stat().st_mtime_ns == before
    os.utime(cap.path, (4e9, 4e9))
    convert(cap, cfg)
    assert out.stat().st_mtime_ns != before


def test_extract_voice_uses_stream1_when_two_tracks(tmp_path, cfg):
    raw = extract_voice(one(tmp_path, audio_streams=2), cfg)
    assert raw.name == "2026-12-12 13-00-00-voice-raw.wav"
    assert abs(peak_hz(read_wav(raw)) - 880) < 5


def test_extract_voice_single_track_uses_stream0(tmp_path, cfg):
    assert abs(peak_hz(read_wav(extract_voice(one(tmp_path), cfg))) - 440) < 5


def test_clean_voice_reduces_60hz_hum(tmp_path, cfg):
    t = np.arange(48000 * 6) / 48000
    x = 0.1 * np.sin(2 * np.pi * 60 * t) + 0.2 * np.sin(2 * np.pi * 440 * t)
    raw = tmp_path / "a b-voice-raw.wav"
    write_wav(raw, x)
    out = clean_voice(raw, cfg)
    assert out.name == "a b-voice-clean.wav"
    y = read_wav(out)
    s = slice(48000, 48000 * 5)  # filters need a moment to settle
    assert band_db(x[s], 55, 65) - band_db(y[s], 55, 65) >= 20
    assert band_db(x[s], 400, 480) - band_db(y[s], 400, 480) < 3  # voice band untouched


def test_clean_voice_same_duration(tmp_path, cfg):
    raw = extract_voice(one(tmp_path, seconds=3), cfg)
    assert abs(len(read_wav(raw)) - len(read_wav(clean_voice(raw, cfg)))) <= 48


def test_clean_voice_does_not_clip(tmp_path, cfg):
    # low-frequency bursts right at full scale overshoot when filtered
    t = np.arange(48000 * 3) / 48000
    x = 0.98 * np.sign(np.sin(2 * np.pi * 110 * t)) * (np.sin(2 * np.pi * 2 * t) > 0)
    raw = tmp_path / "loud-voice-raw.wav"
    write_wav(raw, x)
    assert np.abs(read_wav(clean_voice(raw, cfg))).max() < 0.99


def test_late_audio_keeps_its_place(tmp_path, cfg):
    """Sound that starts 1 s after the picture must still start 1 s in."""
    import subprocess
    src = make_capture(tmp_path, "plain.mp4", 4)
    late = tmp_path / "2026-12-12 13-00-00.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-itsoffset", "1", "-i", str(src), "-map", "0:v", "-map", "1:a",
                    "-c", "copy", str(late)], check=True)
    src.unlink()
    (cap,) = discover(tmp_path)
    x = read_wav(extract_voice(cap, cfg))
    assert abs(np.flatnonzero(np.abs(x) > 0.05)[0] / 48000 - 1.0) < 0.06


def test_voice_is_as_long_as_the_recording(tmp_path, cfg):
    """A picture that outlasts the sound is padded with silence, so nothing at the end is lost."""
    import subprocess
    src = make_capture(tmp_path, "plain.mp4", 6)
    short = tmp_path / "2026-12-12 13-00-00.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-t", "3", "-i", str(src), "-map", "0:v", "-map", "1:a",
                    "-c", "copy", str(short)], check=True)
    src.unlink()
    (cap,) = discover(tmp_path)
    assert abs(len(read_wav(extract_voice(cap, cfg))) / 48000 - 6) < 0.05


def test_clean_voice_skips_noise_reduction_on_already_clean_sound(tmp_path, cfg):
    """A finished render, or a mic that OBS already cleaned, has true silence between words.
    Noise reduction there only dulls the voice (heard as hollow), so it is left out; hum or hiss keeps it."""
    from kdenlive_autocut.audio import voice_chain_for
    t = np.arange(48000 * 6) / 48000
    speech = 0.3 * np.sin(2 * np.pi * 180 * t) * (np.sin(2 * np.pi * 0.5 * t) > 0)   # words with silence between
    clean, noisy = tmp_path / "clean-voice-raw.wav", tmp_path / "noisy-voice-raw.wav"
    write_wav(clean, speech)
    write_wav(noisy, speech + 0.01 * np.random.default_rng(1).standard_normal(len(t)))
    assert "afftdn" not in voice_chain_for(clean, cfg) and "bandreject" not in voice_chain_for(clean, cfg)
    assert voice_chain_for(clean, cfg).startswith("highpass")
    assert voice_chain_for(noisy, cfg) == cfg.voice_chain


def test_clean_voice_evens_out_loud_and_soft_words(tmp_path, cfg):
    """Gentle levelling: a phrase spoken much louder than the next comes out closer to it (smoother to listen to)."""
    t = np.arange(48000 * 8) / 48000
    loud = (t > 1) & (t < 3.5)
    soft = (t > 4.5) & (t < 7)
    x = np.sin(2 * np.pi * 220 * t) * (0.5 * loud + 0.06 * soft) + 0.002 * np.random.default_rng(2).standard_normal(len(t))
    raw = tmp_path / "level-voice-raw.wav"
    write_wav(raw, x)
    y = read_wav(clean_voice(raw, cfg))
    rms = lambda v, m: 20 * np.log10(np.sqrt((v[m] ** 2).mean()))
    assert (rms(x, loud) - rms(x, soft)) - (rms(y, loud) - rms(y, soft)) >= 4


def test_breaths_are_softened_not_cut_and_fade_smoothly():
    from kdenlive_autocut import audio
    assert audio.BREATH_FADE >= 0.05
    from kdenlive_autocut.config import load_config
    assert -12 <= load_config(local=None).breath_db <= -8
