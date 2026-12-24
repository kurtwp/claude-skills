"""Breaths between phrases are found by their sound and turned down in the voice the project plays."""
import wave
from dataclasses import replace

import numpy as np
from kdenlive_autocut.audio import breaths, loud_voice

RATE = 48000


def _band_noise(seconds, low, high, rng):
    """White noise kept to low..high Hz, normalised to an RMS of 1."""
    n = int(seconds * RATE)
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    spec[(freqs < low) | (freqs > high)] = 0
    x = np.fft.irfft(spec, n)
    return x / np.sqrt((x ** 2).mean())


def _voice(seconds):
    """A vowel-like sound: 150 Hz with its harmonics, most of its energy under 1 kHz, RMS 1."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 7))
    return x / np.sqrt((x ** 2).mean())


def _write(path, parts):
    x = np.concatenate(parts)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def _recording(path):
    """speech, breath (1-4 kHz, 0.4 s), speech, an "s" (5-9 kHz, 0.3 s), speech, a short puff (0.08 s), speech,
    a hiss like a breath but with speech right on both sides (a consonant inside a phrase), speech."""
    rng = np.random.default_rng(1)
    speech, quiet = 0.2, 0.2 * 10 ** (-50 / 20)
    hum = lambda s: quiet * rng.standard_normal(int(s * RATE))
    breath = 0.2 * 10 ** (-18 / 20)  # 18 dB under the voice
    return _write(path, [
        speech * _voice(1.0), hum(0.3), breath * _band_noise(0.4, 1000, 4000, rng), hum(0.1),
        speech * _voice(1.0), breath * _band_noise(0.3, 5000, 9000, rng),
        speech * _voice(1.0), hum(0.3), breath * _band_noise(0.08, 1000, 4000, rng), hum(0.3),
        speech * _voice(1.0), breath * _band_noise(0.3, 1000, 4000, rng),
        speech * _voice(1.0),
    ])


def _db(path, start, end):
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    part = x[int(start * RATE):int(end * RATE)]
    return 10 * np.log10((part ** 2).mean() + 1e-12)


def test_a_breath_is_found_but_not_an_s_or_a_short_puff(tmp_path, cfg):
    found = breaths(_recording(tmp_path / "x-voice-clean.wav"), cfg)
    assert len(found) == 1
    start, end = found[0]
    assert abs(start - 1.3) < 0.06 and abs(end - 1.7) < 0.06


def test_the_played_voice_has_breaths_turned_down_and_speech_untouched(tmp_path, cfg):
    clean = _recording(tmp_path / "x-voice-clean.wav")
    loud = loud_voice(clean, cfg)
    before = _db(clean, 1.38, 1.62) - _db(clean, 0.2, 0.8)
    after = _db(loud, 1.38, 1.62) - _db(loud, 0.2, 0.8)
    assert after <= before + cfg.breath_db + 3
    s_before = _db(clean, 3.45, 3.65) - _db(clean, 0.2, 0.8)
    s_after = _db(loud, 3.45, 3.65) - _db(loud, 0.2, 0.8)
    assert abs(s_after - s_before) < 1.5


def test_breaths_are_left_alone_when_the_setting_is_zero(tmp_path, cfg):
    clean = _recording(tmp_path / "x-voice-clean.wav")
    loud = loud_voice(clean, replace(cfg, breath_db=0.0))
    before = _db(clean, 1.38, 1.62) - _db(clean, 0.2, 0.8)
    after = _db(loud, 1.38, 1.62) - _db(loud, 0.2, 0.8)
    assert abs(after - before) < 1.5


def _with_sniff(path):
    """speech, a loud sniff (1-8 kHz, 0.2 s, only 6 dB under the voice) with quiet around it, speech,
    then a loud "s" (5-10 kHz, 0.2 s) with quiet around it, speech."""
    rng = np.random.default_rng(2)
    speech, quiet = 0.2, 0.2 * 10 ** (-50 / 20)
    hum = lambda s: quiet * rng.standard_normal(int(s * RATE))
    loud = 0.2 * 10 ** (-6 / 20)
    return _write(path, [
        speech * _voice(1.0), hum(0.3), loud * _band_noise(0.2, 1000, 8000, rng), hum(0.3),
        speech * _voice(1.0), hum(0.3), loud * _band_noise(0.2, 5000, 10000, rng), hum(0.3),
        speech * _voice(1.0),
    ])


def test_a_loud_sniff_with_quiet_around_it_is_found_but_not_a_lone_s(tmp_path, cfg):
    found = breaths(_with_sniff(tmp_path / "x-voice-clean.wav"), cfg)
    assert len(found) == 1
    start, end = found[0]
    assert abs(start - 1.3) < 0.06 and abs(end - 1.5) < 0.06


def test_a_loud_sniff_ends_up_far_under_the_voice_tail_included(tmp_path, cfg):
    path = tmp_path / "x-voice-clean.wav"
    _with_sniff(path)
    rate = RATE
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    x = x.copy()
    x[int(1.5 * rate):int(1.56 * rate)] = _band_noise(0.06, 200, 900, np.random.default_rng(3)) * 0.2 * 10 ** (-12 / 20)
    _write(path, [x])
    loud = loud_voice(path, cfg)
    assert _db(loud, 1.34, 1.46) - _db(loud, 0.2, 0.8) <= -30
    assert _db(loud, 1.5, 1.56) - _db(loud, 0.2, 0.8) <= -17  # the softer, lower tail (12 dB under the voice) goes with it
