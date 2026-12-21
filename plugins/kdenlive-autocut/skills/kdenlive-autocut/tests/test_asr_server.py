import pytest
from kdenlive_autocut.asr_server.transcribe_words import build_output, classify


@pytest.mark.parametrize("text", ["um", "Um,", " uh", "Uh...", "er", "ah", "Hmm.", "umm", "uhh", "[UM]", " [UH]"])
def test_classify_fillers(text):
    assert classify(text) == "filler"


@pytest.mark.parametrize("text", ["umbrella", "her", "error", "err", "a", "home", "rsync", "--human-readable", "..."])
def test_classify_real_words(text):
    assert classify(text) == "word"


def test_classify_breath():
    assert classify("[BREATH]") == "breath"


def test_output_schema():
    chunks = [
        {"text": " So", "timestamp": (0.5, 0.7)},
        {"text": " um,", "timestamp": (0.8, 1.1)},
        {"text": " rsync", "timestamp": (1.2, None)},  # whisper leaves the last end open
        {"text": " ", "timestamp": (1.3, 1.4)},
    ]
    assert build_output(chunks, "m", duration=1.5) == {
        "model": "m",
        "words": [
            {"text": "So", "start": 0.5, "end": 0.7, "kind": "word"},
            {"text": "um,", "start": 0.8, "end": 1.1, "kind": "filler"},
            {"text": "rsync", "start": 1.2, "end": 1.5, "kind": "word"},
        ],
    }


def test_output_is_empty_for_no_speech():
    assert build_output([], "m", duration=9.0) == {"model": "m", "words": []}


def test_blank_words_from_crisperwhisper_are_fillers():
    # its published vocabulary lacks the um/uh tokens, so they come out as blanks with correct times
    chunks = [{"text": " user", "timestamp": (1.0, 1.4)}, {"text": " ", "timestamp": (1.4, 2.0)},
              {"text": " ", "timestamp": (2.0, 2.0)}]
    words = build_output(chunks, "nyrahealth/CrisperWhisper", duration=3)["words"]
    assert words[1:] == [{"text": "[UM]", "start": 1.4, "end": 2.0, "kind": "filler"}]


def test_audio_is_split_at_quiet_points():
    import numpy as np
    from kdenlive_autocut.asr_server.transcribe_words import split_audio
    rate = 16000
    t = np.arange(rate * 70) / rate
    x = np.sin(2 * np.pi * 200 * t).astype(np.float32)
    for quiet in (20.0, 43.0):
        x[int(quiet * rate):int((quiet + 0.5) * rate)] = 0
    pieces = split_audio(x)
    assert pieces[0][0] == 0 and pieces[-1][1] == len(x)
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:]))  # nothing lost, nothing doubled
    assert all(end - start <= 28 * rate for start, end in pieces)
    assert 20.0 <= pieces[0][1] / rate <= 20.5 and 43.0 <= pieces[1][1] / rate <= 43.5


def test_short_audio_is_one_piece():
    import numpy as np
    from kdenlive_autocut.asr_server.transcribe_words import split_audio
    assert split_audio(np.zeros(16000 * 5, np.float32)) == [(0, 80000)]
    assert split_audio(np.zeros(0, np.float32)) == []


def test_piece_times_are_shifted_to_the_whole_recording():
    from kdenlive_autocut.asr_server.transcribe_words import shift
    assert shift([{"text": " a", "timestamp": (1.0, None)}, {"text": " b", "timestamp": (2.0, 9.0)}], 20.0, 25.0) == [
        {"text": " a", "timestamp": (21.0, 25.0)}, {"text": " b", "timestamp": (22.0, 25.0)}]


def test_a_sound_is_cut_out_with_silence_around_it():
    import numpy as np
    from kdenlive_autocut.asr_server.transcribe_words import RATE, isolate, parse_spans
    assert parse_spans("1.000-1.300,2.5-3") == [(1.0, 1.3), (2.5, 3.0)]
    clip = isolate(np.ones(RATE * 4, np.float32), 1.0, 1.5)
    loud = np.flatnonzero(clip)
    assert loud[0] > 0.5 * RATE and len(clip) - loud[-1] > 0.5 * RATE
    assert abs(len(loud) / RATE - 0.6) < 0.01  # 0.05 s of lead-in and tail
