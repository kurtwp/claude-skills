"""Transcribe IN.wav word by word, keeping the ums: transcribe_words.py IN.wav OUT.json [--model NAME]

With --spans 1.2-1.5,8-8.4 it says instead what each of those stretches sounds like on its own.

Runs on its own (copied to the GPU server), so it imports nothing from the rest of the package.
"""
import argparse
import json
import os
import re
import subprocess
import sys

FILLER = re.compile(r"u+m+|u+h+|er+m|er|a+h+|h+m+")
BREATHS = ("breath", "inhale", "exhale")
RATE = 16000
WHISPER_PROMPT = "Umm, uh, so, like, um."


def classify(text):
    t = text.strip().lower()
    bracketed = re.fullmatch(r"\[([^\]]+)\][.,!?]*", t)
    if bracketed:
        return "breath" if any(b in bracketed[1] for b in BREATHS) else "filler"
    return "filler" if FILLER.fullmatch(re.sub(r"[^\w]", "", t)) else "word"


def build_output(chunks, model, duration):
    words = []
    for c in chunks:
        text = c["text"].strip()
        start, end = c["timestamp"]
        if start is None:
            continue
        end = duration if end is None else end
        if not text:
            # CrisperWhisper's published vocabulary lacks its um/uh tokens (35007, 35481):
            # they arrive as blank words, with correct times.
            if "crisper" not in model.lower() or end <= start:
                continue
            text = "[UM]"
        words.append({"text": text, "start": round(start, 3), "end": round(max(end, start), 3),
                      "kind": classify(text)})
    return {"words": words, "model": model}


def load_audio(path):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-ar", str(RATE), "-ac", "1",
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def split_audio(audio, longest=28.0, shortest=12.0):
    """(start, end) sample pairs of at most `longest` seconds, split where it is quietest.

    The pipeline's own 30 s stitching lost up to 11 s of speech at a time, so each piece is
    transcribed whole instead.
    """
    import numpy as np
    window = RATE // 5
    pieces, start = [], 0
    while len(audio) - start > longest * RATE:
        lo, hi = start + int(shortest * RATE), start + int(longest * RATE)
        spots = range(lo, hi - window, window // 4)
        quietest = min(spots, key=lambda i: float(np.square(audio[i:i + window]).sum()))
        cut = quietest + window // 2
        pieces.append((start, cut))
        start = cut
    if len(audio) > start:
        pieces.append((start, len(audio)))
    return pieces


def shift(chunks, offset, end):
    """Piece times to whole-recording times, never past the end of the piece."""
    out = []
    for c in chunks:
        a, b = c["timestamp"]
        if a is not None:
            a, b = min(a + offset, end), end if b is None else min(b + offset, end)
        out.append({"text": c["text"], "timestamp": (a, b)})
    return out


def parse_spans(text):
    return [tuple(float(t) for t in span.split("-")) for span in text.split(",")]


def isolate(audio, start, end, around=0.05, silence=0.8):
    """One short stretch with silence on both sides, so no neighbouring words suggest an answer."""
    import numpy as np
    quiet = np.zeros(int(silence * RATE), np.float32)
    return np.concatenate([quiet, audio[max(0, round((start - around) * RATE)):round((end + around) * RATE)], quiet])


def transcribe(path, model, spans=None):
    import torch
    from transformers import pipeline, logging

    logging.set_verbosity_error()
    audio = load_audio(path)
    cuda = torch.cuda.is_available()
    asr = pipeline("automatic-speech-recognition", model=model, device="cuda:0" if cuda else "cpu",
                   dtype=torch.float16 if cuda else torch.float32)
    # one beam: transformers cannot give word times for CrisperWhisper's default beam search;
    # the default suppression list dropped whole sentences in testing
    generate = {"language": "en", "task": "transcribe", "num_beams": 1, "suppress_tokens": []}
    if "crisper" not in model.lower():
        ids = asr.tokenizer.get_prompt_ids(WHISPER_PROMPT, return_tensors="pt")
        generate["prompt_ids"] = ids.to(asr.device)

    def hear(piece):
        return asr({"raw": piece.copy(), "sampling_rate": RATE}, return_timestamps="word",
                   generate_kwargs=generate)["chunks"]

    if spans:
        sounds = []
        for start, end in spans:
            clip = isolate(audio, start, end)
            words = build_output(hear(clip), model, len(clip) / RATE)["words"]
            sounds.append({"start": start, "end": end, "words": [{"text": w["text"], "kind": w["kind"]} for w in words]})
        return {"sounds": sounds, "model": model}
    chunks = []
    for start, end in split_audio(audio):
        chunks += shift(hear(audio[start:end]), start / RATE, end / RATE)
    return build_output(chunks, model, len(audio) / RATE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("out")
    ap.add_argument("--model", default="nyrahealth/CrisperWhisper")
    ap.add_argument("--spans", type=parse_spans)
    a = ap.parse_args()
    data = transcribe(a.wav, a.model, a.spans)
    with open(a.out + ".part", "w") as f:
        json.dump(data, f, indent=1)
    os.replace(a.out + ".part", a.out)
    print(f"{len(data.get('words', data.get('sounds')))} {'sounds' if a.spans else 'words'}", file=sys.stderr)


if __name__ == "__main__":
    main()
