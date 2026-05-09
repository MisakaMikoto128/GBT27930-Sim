import json

from config_manager import AppConfig, ChargerConfig, ConfigManager


def test_load_creates_default_when_missing(tmp_path):
    p = tmp_path / "config.json"
    cfg = ConfigManager(str(p)).load()
    assert isinstance(cfg, AppConfig)
    assert cfg.device_name == "GB/T 27930 充电桩模拟器"
    assert cfg.can_baud_rate == 250000
    assert cfg.can_channel == 0
    assert cfg.charger.src_addr == 0x56
    assert p.exists()


def test_load_returns_user_values(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "device_name": "Test Charger",
        "can_baud_rate": 500000,
        "can_channel": 1,
    }), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "Test Charger"
    assert cfg.can_baud_rate == 500000
    assert cfg.can_channel == 1


def test_load_fills_missing_fields(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"device_name": "Partial"}', encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "Partial"
    assert cfg.can_baud_rate == 250000


def test_load_rejects_bad_baud_rate(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"can_baud_rate": 9600}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.can_baud_rate == 250000


def test_load_rejects_bad_channel(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"can_channel": 5}), encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.can_channel == 0


def test_load_handles_corrupt_json(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("not json {{{", encoding="utf-8")
    original_bytes = p.read_bytes()
    cfg = ConfigManager(str(p)).load()
    assert cfg.device_name == "GB/T 27930 充电桩模拟器"
    assert p.read_bytes() == original_bytes  # not overwritten


def test_charger_config_defaults_when_block_missing(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"device_name":"x","can_baud_rate":250000,"can_channel":0}',
                 encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.charger.src_addr == 0x56
    assert cfg.charger.bms_addr == 0xF4
    assert cfg.charger.cml_max_voltage_v == 750.0
    assert cfg.charger.tp_dt_interval_ms == 21


def test_charger_config_overrides(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(
        '{"can_baud_rate":250000,"can_channel":0,'
        '"charger":{"src_addr":80,"bms_addr":240,"cml_max_voltage_v":900.0,'
        '"cml_max_current_a":300.0,"mock_psu_ramp_v_per_s":500.0}}',
        encoding="utf-8")
    cfg = ConfigManager(str(p)).load()
    assert cfg.charger.src_addr == 80
    assert cfg.charger.bms_addr == 240
    assert cfg.charger.cml_max_voltage_v == 900.0
    assert cfg.charger.cml_max_current_a == 300.0
    assert cfg.charger.mock_psu_ramp_v_per_s == 500.0

