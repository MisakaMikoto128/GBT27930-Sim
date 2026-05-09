import json
from pathlib import Path

import pytest

from config_manager import AppConfig, ConfigManager


def test_load_creates_default_when_missing(tmp_path):
    p = tmp_path / "config.json"
    cfg = ConfigManager(str(p)).load()
    assert isinstance(cfg, AppConfig)
    assert cfg.device_name == "250kW Motor Controller"
    assert cfg.can_baud_rate == 500000
    assert cfg.heartbeat_interval_ms == 300
    assert p.exists()
    written = json.loads(p.read_text(encoding="utf-8"))
    assert written["heartbeat_interval_ms"] == 300


def test_load_returns_user_values(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "device_name": "Test Motor",
        "can_baud_rate": 250000,
        "can_channel": 1,
        "speed_max": 5000,
        "speed_min_setpoint": 50,
        "allow_negative_speed": True,
        "heartbeat_interval_ms": 500,
        "query_interval_ms": 200,
        "rx_pump_interval_ms": 50,
        "ui_refresh_interval_ms": 300,
        "link_timeout_ms": 800,
        "chart_window_seconds": 120,
    }), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "Test Motor"
    assert cfg.can_baud_rate == 250000
    assert cfg.can_channel == 1
    assert cfg.speed_max == 5000
    assert cfg.allow_negative_speed is True
    assert cfg.heartbeat_interval_ms == 500


def test_load_fills_missing_fields(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"device_name": "Partial"}', encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "Partial"
    assert cfg.can_baud_rate == 500000
    assert cfg.heartbeat_interval_ms == 300


def test_load_rejects_out_of_range(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"query_interval_ms": 0}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.query_interval_ms == 100
    assert cfg.heartbeat_interval_ms == 300


def test_load_rejects_bad_baud_rate(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"can_baud_rate": 9600}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.can_baud_rate == 500000


def test_load_rejects_bad_channel(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"can_channel": 5}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.can_channel == 0


def test_load_rejects_speed_min_greater_than_max(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"speed_max": 100, "speed_min_setpoint": 200}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.speed_max == 100
    assert cfg.speed_min_setpoint == 10


def test_load_handles_corrupt_json(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("not json {{{", encoding="utf-8")
    original_bytes = p.read_bytes()
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "250kW Motor Controller"
    assert p.read_bytes() == original_bytes  # not overwritten


def test_load_handles_wrong_types(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"speed_max": "hello"}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.speed_max == 3000  # full default fallback


def test_charger_config_defaults_when_block_missing(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text('{"device_name":"x","can_baud_rate":250000,"can_channel":0}',
                        encoding="utf-8")
    from config_manager import ConfigManager
    cfg = ConfigManager(str(cfg_path)).load()
    assert cfg.charger.src_addr == 0x56
    assert cfg.charger.bms_addr == 0xF4
    assert cfg.charger.cml_max_voltage_v == 750.0
    assert cfg.charger.tp_dt_interval_ms == 21


def test_charger_config_overrides(tmp_path):
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        '{"can_baud_rate":250000,"can_channel":0,'
        '"charger":{"src_addr":80,"bms_addr":240,"cml_max_voltage_v":900.0,'
        '"cml_max_current_a":300.0,"mock_psu_ramp_v_per_s":500.0}}',
        encoding="utf-8")
    from config_manager import ConfigManager
    cfg = ConfigManager(str(cfg_path)).load()
    assert cfg.charger.src_addr == 80
    assert cfg.charger.bms_addr == 240
    assert cfg.charger.cml_max_voltage_v == 900.0
    assert cfg.charger.cml_max_current_a == 300.0
    assert cfg.charger.mock_psu_ramp_v_per_s == 500.0
