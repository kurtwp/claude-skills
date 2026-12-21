from pathlib import Path

from kdenlive_autocut.overlays import overlay_rect, overlay_times

from dataclasses import replace

import pytest

POSITIONED = Path(__file__).parent / "fixtures" / "overlays.kdenlive"


def test_overlay_times_every_5_min(cfg):
    times = overlay_times(1250, cfg)  # the 10 s animation would overrun at 1245
    assert [t for kind, t in times if kind == "icon"] == [300, 600, 900, 1200]
    assert [t for kind, t in times if kind == "subscribe"] == [345, 645, 945]
    assert times[:2] == [("icon", 300), ("subscribe", 345)]


def test_overlay_times_short_timeline_empty(cfg):
    assert overlay_times(280, cfg) == []


def test_icon_must_fit_before_the_end(cfg):
    assert overlay_times(303, cfg) == []
    assert overlay_times(306.5, cfg) == [("icon", 300)]


def test_overlay_rect_from_a_project():
    assert overlay_rect(POSITIONED) == (-275, 758, 939, 287)
    assert overlay_rect(POSITIONED, "subscribe.mp4") == (757, 578, 1472, 755)


def test_overlay_rect_scales_to_1080p(tmp_path):
    p = tmp_path / "half.kdenlive"
    p.write_text(POSITIONED.read_text().replace('height="1080"', 'height="540"').replace('width="1920"', 'width="960"'))
    assert overlay_rect(p) == (-550, 1516, 1878, 574)


def test_configured_positions_match_the_example_project(cfg):
    assert tuple(cfg.icon_rect) == overlay_rect(POSITIONED)
    assert tuple(cfg.subscribe_rect) == overlay_rect(POSITIONED, "subscribe.mp4")


def test_without_overlay_files_there_are_no_overlays(cfg):
    assert overlay_times(1250, replace(cfg, icon=None, subscribe=None)) == []


def test_an_icon_alone_still_appears_every_5_min(cfg):
    assert overlay_times(1250, replace(cfg, subscribe=None)) == [("icon", t) for t in (300, 600, 900, 1200)]
