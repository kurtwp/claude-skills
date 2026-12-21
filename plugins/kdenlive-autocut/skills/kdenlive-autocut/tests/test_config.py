from kdenlive_autocut.config import load_config


def test_load_config_defaults():
    cfg = load_config(local=None)
    assert (cfg.width, cfg.height, cfg.fps) == (1920, 1080, 30)
    assert cfg.subscribe_db == -20.0


def test_shared_settings_name_no_overlays_and_no_server():
    cfg = load_config(local=None)
    assert cfg.icon is None and cfg.subscribe is None and cfg.host == ""


def test_load_config_from_path(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(load_config(local=None).source.read_text().replace("subscribe_db = -20.0", "subscribe_db = -25.0"))
    assert load_config(p, local=None).subscribe_db == -25.0


def test_local_settings_override_the_shared_ones(tmp_path):
    mine = tmp_path / "config.toml"
    mine.write_text('[paths]\nicon = "~/channel/icon.png"\n\n[asr]\nhost = "me@gpu-box"\n')
    cfg = load_config(local=mine)
    assert str(cfg.icon).endswith("channel/icon.png") and "~" not in str(cfg.icon)
    assert cfg.host == "me@gpu-box" and cfg.subscribe is None and cfg.fps == 30


def test_a_missing_local_settings_file_is_fine(tmp_path):
    assert load_config(local=tmp_path / "nope.toml").fps == 30


def test_a_misspelt_local_setting_is_explained(tmp_path):
    import pytest
    mine = tmp_path / "config.toml"
    mine.write_text('[asr]\nhots = "me@gpu-box"\n')
    with pytest.raises(ValueError, match="hots"):
        load_config(local=mine)
