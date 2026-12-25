from dataclasses import replace

from kdenlive_autocut import captions
from kdenlive_autocut.config import load_config
from kdenlive_autocut.types import Word


def said(text, start=0.0, step=0.4, kinds=None):
    """Words of text, one every step seconds; kinds marks some as filler."""
    out = []
    for n, t in enumerate(text.split()):
        out.append(Word(t, start + n * step, start + n * step + step * 0.8, (kinds or {}).get(t, "word")))
    return out


def texts(words):
    return " ".join(w.text for w in words)


def test_names_are_spelled_as_in_the_list_also_when_heard_as_several_words_or_slightly_wrong():
    names = ["Ollama", "nvidia-smi", "Ubuntu"]
    words = said("now run nvidia smi and then olama's server on you buntu. Olama works")
    fixed = captions.fix_names(words, names, {"olama": "Ollama", "you buntu": "Ubuntu"})
    assert texts(fixed) == "now run nvidia-smi and then Ollama's server on Ubuntu. Ollama works"
    merged = next(w for w in fixed if w.text == "nvidia-smi")
    assert merged.start == words[2].start and merged.end == words[3].end


def test_similar_ordinary_words_are_not_taken_for_names():
    fixed = captions.fix_names(said("a docket of llamas"), ["Docker", "Ollama"])
    assert texts(fixed) == "a docket of llamas"


def test_ums_breaths_and_stutters_are_left_out():
    words = said("so um the the model [UM] loads", kinds={"[UM]": "filler"})
    assert texts(captions.spoken(words, ["um", "uh"])) == "so the model loads"
    assert texts(captions.spoken(said("then i think i'm done in it"), [])) == "then I think I'm done in it"


def test_captions_break_at_pauses_and_sentences_and_fit_two_lines():
    words = said("This is the first sentence of the video. And here comes a second one that is a good deal "
                 "longer than the first and keeps going on") + said("after a pause", start=30)
    found = captions.cues(words, chars=42, lines=2, longest=6.0)
    assert found[0][2] == "This is the first sentence of the video."
    assert "\n" in found[1][2]  # the long one takes two lines
    for a, b, text in found:
        assert b > a and all(len(line) <= 42 for line in text.splitlines()) and len(text.splitlines()) <= 2
        assert b - a <= 6.0 + 1
    assert found[-1][2] == "after a pause" and found[-1][0] == 30
    assert all(found[n][1] <= found[n + 1][0] for n in range(len(found) - 1))


def test_srt_round_trip():
    found = [(1.0, 2.5, "hello"), (3661.25, 3663.0, "two\nlines")]
    text = captions.srt(found)
    assert "00:00:01,000 --> 00:00:02,500\nhello" in text and "01:01:01,250 --> 01:01:03,000" in text


def test_written_from_the_render(tmp_path, monkeypatch):
    cfg = replace(load_config(local=None), names=["Ollama"], sounds_like={})
    monkeypatch.setattr(captions, "render_words", lambda video, cfg, work: said("um install olama now", step=0.5,
                                                                                kinds={"um": "filler"}))
    out = tmp_path / "video.srt"
    found = captions.write_captions(tmp_path / "video.mp4", cfg, out, tmp_path / "work")
    assert [t for _, _, t in found] == ["install Ollama now"]
    assert captions.read_srt(out) == [(found[0][0], round(found[0][1], 3), "install Ollama now")]


def test_your_own_names_add_to_the_skills(tmp_path):
    mine = tmp_path / "mine.toml"
    mine.write_text('[captions]\nnames = ["Home Assistant"]\n[captions.sounds_like]\n"prox mox" = "Proxmox"\n')
    cfg = load_config(local=mine)
    assert "Ollama" in cfg.names and "Home Assistant" in cfg.names
    assert cfg.sounds_like["prox mox"] == "Proxmox" and cfg.sounds_like["olama"] == "Ollama"
