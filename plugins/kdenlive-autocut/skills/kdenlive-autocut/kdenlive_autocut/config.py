import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "config.toml"
STARTER = Path(__file__).resolve().parent.parent / "characters" / "starter"
# Your own settings (overlay files, GPU server): only what differs from config.toml. Kept outside the skill's
# folder, so an update of the skill never overwrites it and it is never shared.
LOCAL = Path("~/.config/kdenlive-autocut/config.toml").expanduser()


@dataclass(frozen=True)
class Config:
    source: Path
    # paths
    icon: Path | None       # None: no channel icon
    subscribe: Path | None  # None: no subscribe animation
    end_screen: Path | None  # None: no end screen clip
    # video
    width: int
    height: int
    fps: int
    vaapi_device: str
    # audio
    voice_chain: str
    voice_range_db: float
    phantom_range_db: float
    target_lufs: float
    peak_db: float
    breath_db: float
    # asr
    host: str
    server_dir: str
    model: str
    # cuts
    pad: float
    silence_min: float
    silence_keep: float
    still_threshold: float
    small_change: float
    wait_min: float
    active_speed: float
    wait_plays: float
    max_speed: float
    repeat_words: int
    repeat_window: float
    flag_speech_over: float
    # review
    lean: bool
    # short version
    short_wait: float
    short_share: float
    short_min: float
    caption_seconds: float
    # zoom
    zoom: bool
    zoom_min: float
    zoom_max: float
    zoom_gap: float
    zoom_min_seconds: float
    zoom_max_seconds: float
    zoom_ease: float
    zoom_typing: float
    zoom_screen_max: float
    zoom_words: list
    # overlays
    chapter_cards: bool
    chapter_card_seconds: float
    first: float
    every: float
    subscribe_delay: float
    icon_seconds: float
    icon_rect: list
    icon_fade: float
    subscribe_rect: list
    subscribe_db: float
    subscribe_green: str
    subscribe_green_variance: float
    # characters
    characters: Path | None  # None: no cartoon characters
    presenter_height: int
    helper_height: int
    character_seconds: float
    helper_seconds: float
    helper_gap: float
    helper_words: list
    # captions
    names: list
    sounds_like: dict
    fillers: list
    caption_chars: int
    caption_lines: int
    caption_max_seconds: float
    # upload pack
    font: str
    thumbnails: int
    # vertical shorts
    vertical_count: int
    vertical_min: float
    vertical_max: float
    vertical_words: list
    vertical_end_text: str
    vertical_end_seconds: float
    # story
    cast: Path | None        # None: the characters folder's pictures
    browser: str             # empty: the first of Chrome and Chromium that is installed
    story_workers: int       # 0: half the processor's cores, at most 8


def load_config(path=None, local=...) -> Config:
    """config.toml (or path), with the user's own settings file (LOCAL unless given; None for none) on top."""
    local = LOCAL if local is ... else local
    source = Path(path or DEFAULT)
    data = tomllib.loads(source.read_text())
    flat = {k: v for section in data.values() for k, v in section.items()}
    if local is not None and Path(local).exists():
        mine = {k: v for section in tomllib.loads(Path(local).read_text()).values() for k, v in section.items()}
        unknown = sorted(set(mine) - set(flat))
        if unknown:
            raise ValueError(f"{local}: unknown setting {', '.join(unknown)} (see {source} for the names)")
        # your own names add to the skill's list, so an update of the skill still brings its new ones
        if "names" in mine:
            mine["names"] = flat["names"] + [n for n in mine["names"] if n not in flat["names"]]
        if "sounds_like" in mine:
            mine["sounds_like"] = {**flat["sounds_like"], **mine["sounds_like"]}
        flat.update(mine)
    if flat["characters"] == "starter":  # the simple set that comes with the skill
        flat["characters"] = str(STARTER)
    for key in ("icon", "subscribe", "end_screen", "characters", "cast"):
        flat[key] = Path(flat[key]).expanduser() if flat[key] else None
    if flat["characters"] and not flat["characters"].is_dir():
        raise ValueError(f"the characters folder {flat['characters']} does not exist (set characters to a folder of "
                         f'character pictures, to "starter" for the ones that come with the skill, or to "" for none)')
    return Config(source=source, **flat)
