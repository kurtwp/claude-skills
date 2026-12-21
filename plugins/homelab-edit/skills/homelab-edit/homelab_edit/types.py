from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Capture:
    path: Path
    order: int
    duration: float
    audio_streams: int


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    kind: str = "word"  # word | filler | breath | noise (heard only when played alone)


@dataclass(frozen=True)
class Segment:
    capture: str  # file name of the capture
    start: float
    end: float
    action: str = "keep"  # keep | cut | speed
    speed: float = 1.0
    reason: str = ""
    flag: bool = False
    chapter: str = ""  # a YouTube chapter of this name starts here
    subscribe: bool = False  # the subscribe animation plays here (after the first payoff)
