"""Word-by-word transcription: on the GPU server when one is set and answers, otherwise on this computer."""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from .media import is_fresh
from .types import Word

SCRIPTS = Path(__file__).resolve().parent / "asr_server"
LOCAL_ASR = Path(__file__).resolve().parent.parent / ".asr-local"


def read_words(path) -> list[Word]:
    return [Word(w["text"], w["start"], w["end"], w["kind"]) for w in json.loads(Path(path).read_text())["words"]]


def transcribe(clean_wav, cfg, run=subprocess.run) -> list[Word]:
    out = clean_wav.with_name(clean_wav.name.replace("-voice-clean.wav", "-words.json"))
    if not is_fresh(out, clean_wav):
        _ask(clean_wav, out, cfg, run)
    return read_words(out)


def listen(clean_wav, spans, cfg, run=subprocess.run) -> list[dict]:
    """What each (start, end) of the recording sounds like on its own: [{start, end, words}]."""
    if not spans:
        return []
    out = clean_wav.with_name(clean_wav.name.replace("-voice-clean.wav", "-sounds.json"))
    if is_fresh(out, clean_wav):
        saved = json.loads(out.read_text())["sounds"]
        if [(s["start"], s["end"]) for s in saved] == list(spans):
            return saved
    _ask(clean_wav, out, cfg, run, ["--spans", ",".join(f"{a:.3f}-{b:.3f}" for a, b in spans)])
    return json.loads(out.read_text())["sounds"]


def _ask(wav, out, cfg, run, extra=()):
    part = out.with_name(out.name + ".part")
    try:
        if not cfg.host:
            _local(wav, part, cfg, run, extra)
        elif _server_answers(cfg, run):
            _remote(wav, part, cfg, run, extra)
        else:
            server = cfg.host.split("@")[-1]
            print(f"GPU server {server} unreachable; transcribing on this computer (slow)", file=sys.stderr)
            _local(wav, part, cfg, run, extra)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)


def _server_answers(cfg, run):
    return run(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", cfg.host, "true"]).returncode == 0


def _remote(wav, part, cfg, run, extra):
    base = cfg.server_dir.rstrip("/")
    remote_wav, remote_json = f"{base}/in/{wav.name}", f"{base}/out/{wav.stem}.json"

    def ssh(*args):
        return run(["ssh", "-o", "BatchMode=yes", cfg.host, shlex.join(args)], check=True)

    # scp speaks SFTP, so remote paths are taken literally and need no extra quoting
    run(["scp", "-q", SCRIPTS / "transcribe_words.py", f"{cfg.host}:{base}/transcribe_words.py"], check=True)
    run(["scp", "-q", wav, f"{cfg.host}:{remote_wav}"], check=True)
    try:
        ssh("env", f"HF_HOME={base}/hf", "HF_HUB_OFFLINE=1", f"{base}/.venv/bin/python",
            f"{base}/transcribe_words.py", remote_wav, remote_json, "--model", cfg.model, *extra)
        run(["scp", "-q", f"{cfg.host}:{remote_json}", part], check=True)
    finally:
        # unchecked, so a failed tidy-up never hides the real error
        run(["ssh", "-o", "BatchMode=yes", cfg.host, shlex.join(["rm", "-f", remote_wav, remote_json])])


def _local(wav, part, cfg, run, extra):
    if not (LOCAL_ASR / ".ready").exists():
        print("First time on this computer: installing the transcriber (several GB).", file=sys.stderr)
        LOCAL_ASR.mkdir(exist_ok=True)
        run(["cp", SCRIPTS / "setup.sh", LOCAL_ASR / "setup.sh"], check=True)
        run(["bash", LOCAL_ASR / "setup.sh", "cpu"], check=True, env={**os.environ, "MODEL": cfg.model})
    run([LOCAL_ASR / ".venv/bin/python", SCRIPTS / "transcribe_words.py", wav, part, "--model", cfg.model, *extra],
        check=True, env={**os.environ, "HF_HOME": str(LOCAL_ASR / "hf")})
