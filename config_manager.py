import json
import os
import sys
from dataclasses import dataclass, asdict


_VALID_BAUDS = (125000, 250000, 500000, 1000000)


@dataclass
class AppConfig:
    device_name: str = "250kW Motor Controller"
    can_baud_rate: int = 500000
    can_channel: int = 0
    speed_max: int = 3000
    speed_min_setpoint: int = 10
    allow_negative_speed: bool = False
    heartbeat_interval_ms: int = 300
    query_interval_ms: int = 100
    rx_pump_interval_ms: int = 30
    ui_refresh_interval_ms: int = 200
    link_timeout_ms: int = 500
    chart_window_seconds: int = 60


def _warn(msg: str) -> None:
    print(f"[config] WARNING: {msg}", file=sys.stderr)


class ConfigManager:
    def __init__(self, config_path: str = "config.json"):
        self._path = config_path

    def load(self) -> AppConfig:
        if not os.path.exists(self._path):
            default = AppConfig()
            try:
                with open(self._path, "w", encoding="utf-8") as f:
                    json.dump(asdict(default), f, ensure_ascii=False, indent=2)
            except OSError as e:
                _warn(f"failed to write default config: {e}")
            return default

        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            _warn(f"corrupt config, using defaults (no overwrite): {e}")
            return AppConfig()

        if not isinstance(data, dict):
            _warn("config root is not an object; using defaults")
            return AppConfig()

        try:
            return self._coerce(data)
        except (TypeError, ValueError) as e:
            _warn(f"config type error, using defaults: {e}")
            return AppConfig()

    @staticmethod
    def _coerce(data: dict) -> AppConfig:
        d = AppConfig()

        def _i(key, lo=None, hi=None):
            if key not in data:
                return getattr(d, key)
            v = int(data[key])
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                _warn(f"{key}={v} out of range, using default {getattr(d, key)}")
                return getattr(d, key)
            return v

        baud = _i("can_baud_rate")
        if baud not in _VALID_BAUDS:
            _warn(f"can_baud_rate={baud} not in {_VALID_BAUDS}, using default")
            baud = d.can_baud_rate

        ch = _i("can_channel")
        if ch not in (0, 1):
            _warn(f"can_channel={ch} invalid, using default")
            ch = d.can_channel

        speed_max = _i("speed_max", lo=1)
        speed_min = _i("speed_min_setpoint", lo=0)
        if speed_min > speed_max:
            _warn("speed_min_setpoint > speed_max, using default min")
            speed_min = d.speed_min_setpoint

        return AppConfig(
            device_name=str(data.get("device_name", d.device_name)),
            can_baud_rate=baud,
            can_channel=ch,
            speed_max=speed_max,
            speed_min_setpoint=speed_min,
            allow_negative_speed=bool(data.get("allow_negative_speed", d.allow_negative_speed)),
            heartbeat_interval_ms=_i("heartbeat_interval_ms", lo=10),
            query_interval_ms=_i("query_interval_ms", lo=10),
            rx_pump_interval_ms=_i("rx_pump_interval_ms", lo=10),
            ui_refresh_interval_ms=_i("ui_refresh_interval_ms", lo=10),
            link_timeout_ms=_i("link_timeout_ms", lo=10),
            chart_window_seconds=_i("chart_window_seconds", lo=1),
        )
