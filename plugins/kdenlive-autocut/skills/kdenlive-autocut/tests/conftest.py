import subprocess
from dataclasses import replace

import pytest

from kdenlive_autocut import config
from kdenlive_autocut.config import load_config


@pytest.fixture(scope="session")
def overlay_files(tmp_path_factory):
    """Stand-ins for a channel icon and a 10 s green-screen subscribe animation, made once per test run."""
    folder = tmp_path_factory.mktemp("overlays")
    icon, subscribe = folder / "icon.png", folder / "subscribe.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=orange:s=140x139", "-frames:v", "1", icon],
                   check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x60fb02:s=1920x1080:r=24000/1001:d=9.97",
                    "-f", "lavfi", "-i", "sine=f=880:d=9.97", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", subscribe], check=True)
    return icon, subscribe


@pytest.fixture(scope="session")
def session_cfg(overlay_files):
    """The shared settings, with overlay files and a GPU server set as a user would."""
    icon, subscribe = overlay_files
    return replace(load_config(local=None), icon=icon, subscribe=subscribe, host="me@192.0.2.15")


@pytest.fixture
def cfg(session_cfg):
    return session_cfg


@pytest.fixture(autouse=True)
def no_local_settings(monkeypatch, tmp_path_factory):
    """The tests never read the settings of whoever runs them."""
    monkeypatch.setattr(config, "LOCAL", tmp_path_factory.getbasetemp() / "no-local-settings.toml")
    monkeypatch.setattr("kdenlive_autocut.characters.ROTATION", tmp_path_factory.mktemp("rot") / "rotation.json")


def make_capture(tmp_path, name, seconds, audio_streams=1, speech_pattern=None, size="640x360"):
    """A synthetic capture. Audio stream i is a 440*(i+1) Hz tone, on only during speech_pattern."""
    out = tmp_path / name
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d={seconds}"]
    gate = "1" if speech_pattern is None else "+".join(f"between(t,{a},{b})" for a, b in speech_pattern) or "0"
    for i in range(audio_streams):
        cmd += ["-f", "lavfi", "-i", f"aevalsrc='0.3*sin(2*PI*{440 * (i + 1)}*t)*({gate})':s=48000:d={seconds}"]
    for i in range(audio_streams + 1):
        cmd += ["-map", str(i)]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)]
    subprocess.run(cmd, check=True)
    return out
