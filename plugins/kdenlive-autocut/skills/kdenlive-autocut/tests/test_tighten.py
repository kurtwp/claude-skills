import numpy as np
import pytest
from kdenlive_autocut.audio import hidden, split_hidden, tighten
from kdenlive_autocut.types import Word
from test_convert_audio import write_wav


@pytest.fixture
def wav(tmp_path):
    """5 s of quiet with a voice-like tone at 1.0-1.5 and 4.0-5.0."""
    t = np.arange(48000 * 5) / 48000
    on = ((t >= 1.0) & (t < 1.5)) | (t >= 4.0)
    x = 0.2 * np.sin(2 * np.pi * 300 * t) * on + 0.0002 * np.random.default_rng(0).standard_normal(len(t))
    write_wav(tmp_path / "x.wav", x)
    return tmp_path / "x.wav"


@pytest.fixture
def tones(tmp_path):
    """Writes 5 s of quiet with a voice-like tone at each (start, end)."""
    def make(*spans):
        t = np.arange(48000 * 5) / 48000
        on = np.any([(t >= a) & (t < b) for a, b in spans], axis=0)
        x = 0.2 * np.sin(2 * np.pi * 300 * t) * on + 0.0002 * np.random.default_rng(0).standard_normal(len(t))
        write_wav(tmp_path / "tones.wav", x)
        return tmp_path / "tones.wav"
    return make


def test_silence_before_and_after_a_word_is_trimmed(wav, cfg):
    (a, b) = tighten([Word("early", 0.0, 2.8), Word("late", 2.8, 5.0)], wav, cfg)
    assert (a.start, a.end) == pytest.approx((1.0, 1.5), abs=0.1)
    assert (b.start, b.end) == pytest.approx((4.0, 5.0), abs=0.1)
    assert a.start <= 1.0 and a.end >= 1.5 and b.start <= 4.0  # never clips the sound itself


def test_word_that_already_fits_is_unchanged(wav, cfg):
    w = Word("ok", 4.0, 5.0)
    assert tighten([w], wav, cfg) == [w]


def test_words_invented_over_silence_are_dropped(wav, cfg):
    real = Word("late", 4.0, 5.0)
    assert tighten([Word("The", 2.0, 3.5), Word("The", 3.5, 3.5), real], wav, cfg) == [real]


def test_lone_punctuation_is_not_a_word(wav, cfg):
    assert tighten([Word(".", 4.0, 4.5), Word("[UM]", 4.5, 5.0, "filler")], wav, cfg) == [Word("[UM]", 4.5, 5.0, "filler")]


def test_tightened_times_are_plain_numbers(wav, cfg):
    (w,) = tighten([Word("late", 2.8, 5.0)], wav, cfg)
    assert type(w.start) is float and type(w.end) is float  # numpy numbers cannot be saved as JSON


def tone_wav(tmp_path, on):
    t = np.arange(48000 * 4) / 48000
    gate = sum(((t >= a) & (t < b)) for a, b in on) > 0
    write_wav(tmp_path / "t.wav", 0.2 * np.sin(2 * np.pi * 300 * t) * gate)
    return tmp_path / "t.wav"


def test_touching_words_are_separated_at_a_dip(tmp_path, cfg):
    wav = tone_wav(tmp_path, [(1.0, 1.46), (1.54, 2.2)])
    a, b = tighten([Word("so", 1.0, 1.5), Word("um", 1.5, 2.2, "filler")], wav, cfg)
    assert (a.end, b.start) == pytest.approx((1.46, 1.54), abs=0.025)


def test_touching_words_without_a_dip_stay_touching(tmp_path, cfg):
    wav = tone_wav(tmp_path, [(1.0, 2.2)])
    words = [Word("so", 1.0, 1.5), Word("um", 1.5, 2.2, "filler")]
    assert tighten(words, wav, cfg) == words


def test_unheard_finds_sound_without_words(tmp_path, cfg):
    from kdenlive_autocut.audio import unheard
    wav = tone_wav(tmp_path, [(0.5, 1.0), (2.0, 3.0), (3.5, 3.6)])  # the last is a click
    ((start, end),) = unheard([Word("hi", 0.5, 1.0)], wav, cfg)
    assert (start, end) == pytest.approx((2.0, 3.0), abs=0.03)


def sound(start, end, *words):
    return {"start": start, "end": end, "words": [{"text": t, "kind": k} for t, k in words]}


UM = ("[UM]", "filler")


def test_a_second_sound_inside_a_word_is_found(tones, cfg):
    path = tones((0.5, 1.0), (2.0, 2.3), (3.0, 3.2))
    words = [Word("around", 0.5, 1.0), Word("is", 1.0, 3.3)]
    spans = hidden(words, path, cfg)
    assert [(round(a, 1), round(b, 1)) for a, b in spans] == [(2.0, 2.3), (3.0, 3.2)]
    assert hidden([Word("around", 0.5, 1.0), Word("is", 2.9, 3.3)], path, cfg) == []


def test_a_throat_clear_hidden_in_a_word_is_split_off(tones, cfg):
    path = tones((0.5, 1.0), (2.0, 2.3), (3.0, 3.2))
    words = [Word("around", 0.5, 1.0), Word("is", 1.0, 3.3)]
    out = split_hidden(words, [sound(2.0, 2.3, UM, ("-hmm.", "filler"), (".", "word")), sound(3.0, 3.2, ("is", "word"))])
    assert out[:2] == [words[0], Word("[UM]", 2.0, 2.3, "noise")] and (out[2].text, out[2].end) == ("is", 3.26)


def test_speech_hidden_in_a_word_is_kept_as_speech(cfg):
    out = split_hidden([Word("so", 1.0, 3.3)], [sound(1.2, 1.5, ("So", "word")), sound(3.0, 3.2, ("we", "word"))])
    assert [(w.text, round(w.start, 2), round(w.end, 2)) for w in out] == [("so", 1.14, 1.56), ("so", 2.94, 3.26)]


def test_an_um_stretched_over_a_quiet_wait_is_not_an_um(tones, cfg):
    """It would otherwise be cut, and the terminal wait under it with it."""
    path = quiet_click(tones((0.2, 1.0), (4.6, 5.0)))
    words = [Word("a", 0.2, 1.0), Word("[UM]", 1.1, 4.4, "filler"), Word("b", 4.6, 5.0)]
    assert [w.text for w in tighten(words, path, cfg)] == ["a", "b"]


def test_a_word_stretched_over_a_quiet_wait_shrinks_to_its_sound(tones, cfg):
    path = quiet_click(tones((0.2, 1.0), (4.6, 5.0)))
    (_, w, _) = tighten([Word("a", 0.2, 1.0), Word("All", 1.1, 4.4), Word("b", 4.6, 5.0)], path, cfg)
    assert w.start < 3.0 < w.end and w.end - w.start < 0.8


def quiet_click(path):
    """Adds a sound at 3.0 s that is above the noise but well below voice level."""
    import wave
    with wave.open(str(path)) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32768
    t = np.arange(len(x)) / 48000
    write_wav(path, x + 0.005 * np.sin(2 * np.pi * 300 * t) * ((t >= 2.98) & (t < 3.04)))
    return path


def test_a_word_said_in_two_parts_keeps_both(tones, cfg):
    """Like "A2": the parts are closer together than a word and an um would be."""
    (w,) = tighten([Word("A2", 0.5, 3.0)], tones((1.0, 1.4), (1.65, 2.1)), cfg)
    assert w.start <= 1.0 and w.end >= 2.1


def test_a_word_whose_sound_goes_on_is_not_cut_short(tones, cfg):
    """Like "PC", which the transcriber ended before the C."""
    path = tones((1.0, 1.75), (4.0, 5.0))
    a, b = tighten([Word("PC", 1.0, 1.45), Word("next", 4.0, 5.0)], path, cfg)
    assert 1.75 <= a.end <= 1.85 and b.start == 4.0


def test_the_sound_going_on_never_runs_into_the_next_word(tones, cfg):
    a, b = tighten([Word("a", 1.0, 1.45), Word("um", 1.6, 2.0, "filler")], tones((1.0, 2.0)), cfg)
    assert a.end <= b.start
