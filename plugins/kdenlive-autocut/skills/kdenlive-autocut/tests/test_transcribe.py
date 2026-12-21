import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest
from kdenlive_autocut.transcribe import transcribe
from kdenlive_autocut.types import Word

WORDS = {"words": [{"text": "Hi", "start": 0.1, "end": 0.4, "kind": "word"},
                   {"text": "um", "start": 0.5, "end": 0.8, "kind": "filler"}], "model": "m"}


class FakeRun:
    """Stands in for subprocess.run: records calls and writes the JSON that scp or the local script would."""

    def __init__(self, ssh_ok=True, remote_fails=False):
        self.calls, self.ssh_ok, self.remote_fails = [], ssh_ok, remote_fails

    def __call__(self, cmd, **kw):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        if cmd[0] == "ssh" and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 0 if self.ssh_ok else 255)
        if cmd[0] == "ssh" and "transcribe_words.py" in cmd[-1] and self.remote_fails:
            raise subprocess.CalledProcessError(1, cmd, stderr="CUDA out of memory")
        if cmd[0] == "scp" and cmd[-1].endswith(".part"):
            Path(cmd[-1]).write_text(json.dumps(WORDS))
        if "transcribe_words.py" in " ".join(cmd) and cmd[0] != "ssh" and cmd[0] != "scp":
            Path(cmd[cmd.index("--model") - 1]).write_text(json.dumps(WORDS))
        return subprocess.CompletedProcess(cmd, 0)


@pytest.fixture
def wav(tmp_path):
    p = tmp_path / "2026-12-12 13-00-00-voice-clean.wav"
    p.write_bytes(b"RIFF")
    return p


def test_reads_words_json(wav, cfg):
    words = transcribe(wav, cfg, run=FakeRun())
    assert words == [Word("Hi", 0.1, 0.4, "word"), Word("um", 0.5, 0.8, "filler")]
    assert json.loads((wav.parent / "2026-12-12 13-00-00-words.json").read_text()) == WORDS


def test_remote_command_quotes_paths_with_spaces(wav, cfg):
    run = FakeRun()
    transcribe(wav, cfg, run=run)
    remote = next(c[-1] for c in run.calls if c[0] == "ssh" and "transcribe_words.py" in c[-1])
    args = shlex.split(remote)
    assert any(a.endswith("/in/" + wav.name) for a in args)
    upload = next(c for c in run.calls if c[0] == "scp" and str(wav) in c)
    assert upload[-1] == f"{cfg.host}:{cfg.server_dir}/in/{wav.name}"


def test_remote_wav_is_deleted_even_when_transcribing_fails(wav, cfg):
    run = FakeRun(remote_fails=True)
    with pytest.raises(subprocess.CalledProcessError):
        transcribe(wav, cfg, run=run)
    assert any(c[0] == "ssh" and shlex.split(c[-1])[0] == "rm" and wav.name in c[-1] for c in run.calls)


def test_falls_back_to_local_when_ssh_fails(wav, cfg, capsys):
    run = FakeRun(ssh_ok=False)
    assert len(transcribe(wav, cfg, run=run)) == 2
    assert "GPU server 192.0.2.15 unreachable; transcribing on this computer (slow)" in capsys.readouterr().err
    assert not any(c[0] == "scp" for c in run.calls)


def test_skips_when_fresh(wav, cfg):
    transcribe(wav, cfg, run=FakeRun())
    run = FakeRun()
    assert len(transcribe(wav, cfg, run=run)) == 2
    assert run.calls == []
    os.utime(wav, (4e9, 4e9))
    transcribe(wav, cfg, run=run)
    assert run.calls


def test_listen_sends_the_times_and_is_cached(wav, cfg):
    from kdenlive_autocut.transcribe import listen
    heard = {"sounds": [{"start": 1.0, "end": 1.3, "words": [{"text": "[UM]", "kind": "filler"}]}]}

    class Run(FakeRun):
        def __call__(self, cmd, **kw):
            done = super().__call__(cmd, **kw)
            if str(cmd[0]) == "scp" and str(cmd[-1]).endswith(".part"):
                Path(cmd[-1]).write_text(json.dumps(heard))
            return done

    run = Run()
    assert listen(wav, [(1.0, 1.3)], cfg, run=run) == heard["sounds"]
    remote = next(shlex.split(c[-1]) for c in run.calls if c[0] == "ssh" and "transcribe_words.py" in c[-1])
    assert remote[remote.index("--spans") + 1] == "1.000-1.300"
    again = Run()
    assert listen(wav, [(1.0, 1.3)], cfg, run=again) == heard["sounds"] and not again.calls
    listen(wav, [(2.0, 2.3)], cfg, run=again)  # other sounds: ask again
    assert again.calls
    assert listen(wav, [], cfg, run=(quiet := Run())) == [] and not quiet.calls


def test_without_a_server_it_transcribes_here_without_trying_ssh(wav, cfg, capsys):
    from dataclasses import replace
    run = FakeRun()
    assert len(transcribe(wav, replace(cfg, host=""), run=run)) == 2
    assert not any(c[0] in ("ssh", "scp") for c in run.calls)
    assert "unreachable" not in capsys.readouterr().err
