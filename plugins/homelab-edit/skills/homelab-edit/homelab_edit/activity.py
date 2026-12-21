"""How much the screen changes over time, so terminal waits can be told from dead air."""
import json
import subprocess
from dataclasses import asdict, dataclass

import numpy as np

from .media import CONVERTED, is_fresh

RATE = 2  # samples per second
WIDTH, HEIGHT, TILE = 640, 360, 20
LOOK_BACK = 3  # samples; a blinking cursor has looked the same within this time


@dataclass
class Activity:
    """Sample i compares the screen at i/2 s with earlier ones (sample 0 is 0)."""
    whole: list[float]  # average grey-level change since the sample before
    local: list[float]  # change in the busiest small tile, ignoring what merely blinks


def activity(video, cfg) -> Activity:
    out = video.with_name(video.stem.removesuffix(CONVERTED) + "-activity.json")
    if is_fresh(out, video):
        saved = json.loads(out.read_text())
        if isinstance(saved, dict):  # older versions saved only a list
            return Activity(**saved)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-an",
           "-vf", f"fps={RATE},scale={WIDTH}:{HEIGHT}:flags=area,format=gray", "-f", "rawvideo", "-"]
    found, recent, size = Activity([], []), [], WIDTH * HEIGHT
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while len(buf := proc.stdout.read(size)) == size:
            frame = np.frombuffer(buf, np.uint8).reshape(HEIGHT, WIDTH).astype(np.int16)
            tiles = [np.abs(frame - old).reshape(HEIGHT // TILE, TILE, WIDTH // TILE, TILE).mean(axis=(1, 3))
                     for old in recent]  # newest first
            found.whole.append(round(float(tiles[0].mean()), 4) if tiles else 0.0)
            found.local.append(round(float(np.minimum.reduce(tiles).max()), 4) if tiles else 0.0)
            recent = [frame, *recent][:LOOK_BACK]
    if proc.returncode:
        raise ValueError(f"ffmpeg could not read {video}")
    out.write_text(json.dumps(asdict(found)))
    return found
