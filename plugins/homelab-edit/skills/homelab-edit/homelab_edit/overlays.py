"""Where and when the channel icon and subscribe animation appear."""
from collections import Counter
from pathlib import Path

from lxml import etree

from .media import probe


def overlay_rect(project, resource="icon.png") -> tuple:
    """The position an image or clip most often has in an existing project, for a 1920x1080 picture."""
    root = etree.parse(str(project)).getroot()

    def prop(element, name):
        return element.findtext(f"property[@name='{name}']") or ""

    ids = {e.get("id") for e in root.iter("producer", "chain") if Path(prop(e, "resource")).name == resource}
    rects = Counter()
    for entry in root.iter("entry"):
        if entry.get("producer") in ids:
            for effect in entry.findall("filter"):
                if prop(effect, "mlt_service") == "qtblend" and prop(effect, "rect"):
                    # "00:00:00.000=-275 758 939 287 1.000000;..." -> the first position
                    rects[tuple(map(float, prop(effect, "rect").split(";")[0].split("=")[-1].split()[:4]))] += 1
    if not rects:
        raise ValueError(f"{resource} has no position in {project}")
    profile = root.find("profile")
    sx, sy = 1920 / int(profile.get("width")), 1080 / int(profile.get("height"))
    x, y, w, h = rects.most_common(1)[0][0]
    return round(x * sx), round(y * sy), round(w * sx), round(h * sy)


def overlay_times(timeline_len, cfg, subscribe_at=None) -> list:
    """("icon" | "subscribe", start) for everything that fits before the end.

    With subscribe_at (a spot chosen after the first payoff) the first subscribe plays there, its icon
    shortly before, and the usual rhythm goes on from that icon, also in a video under five minutes.
    """
    if subscribe_at is None and timeline_len < cfg.first or not (cfg.icon or cfg.subscribe):
        return []
    animation = probe(cfg.subscribe)["duration"] if cfg.subscribe else 0.0
    times = []
    at = cfg.first if subscribe_at is None else max(0.0, subscribe_at - cfg.subscribe_delay)
    if subscribe_at is not None and subscribe_at - at != cfg.subscribe_delay:  # too near the start for the icon
        times.append(("icon", at))
        if subscribe_at + animation <= timeline_len:
            times.append(("subscribe", subscribe_at))
        at += cfg.every
    while at < timeline_len:
        if at + cfg.icon_seconds <= timeline_len:
            times.append(("icon", at))
        if at + cfg.subscribe_delay + animation <= timeline_len:
            times.append(("subscribe", at + cfg.subscribe_delay))
        at += cfg.every
    return [(kind, t) for kind, t in times if (cfg.icon if kind == "icon" else cfg.subscribe)]
