"""Tests for config."""

from dali2mqtt.config import Config
from dali2mqtt.dali2mqtt import build_parser
import yaml
import pytest
import voluptuous as vol

def test_load_config(tmp_path):
    args = build_parser().parse_args(["--config", str(tmp_path / "config.yaml")])

    cfg = Config(args)

    assert cfg.mqtt_conf == ('localhost', 1883, None, None, 'dali2mqtt')
    assert cfg.dali_driver == "hasseb"
    assert cfg.dali_socket == "/run/dali.sock"
    assert cfg.ha_discovery_prefix == "homeassistant"
    assert cfg.log_level == "info"
    assert cfg.log_color == False
    assert cfg.devices_names_file == "devices.yaml"
    cfg._watchdog_observer.stop()
    cfg._watchdog_observer.join()


def test_dalibb_config_and_cli(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("dali_driver: dalibb\ndali_socket: /tmp/from-yaml.sock\n")
    args = build_parser().parse_args(["--config", str(path), "--dali-socket", "/tmp/override.sock"])
    cfg = Config(args)
    try:
        assert cfg.dali_driver == "dalibb"
        assert cfg.dali_socket == "/tmp/override.sock"
        assert yaml.safe_load(path.read_text())["dali_socket"] == "/tmp/override.sock"
    finally:
        cfg._watchdog_observer.stop()
        cfg._watchdog_observer.join()


def test_empty_socket_path_is_invalid():
    from dali2mqtt.config import CONF_SCHEMA
    with pytest.raises(vol.Invalid):
        CONF_SCHEMA({"dali_driver": "dalibb", "dali_socket": ""})
