# 250kW 电机控制上位机重写 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把现有英飞源 REG1K0100A2 充电模块组控制上位机重写为单页 250kW 电机驱动器控制上位机，支持转速显示/设置、Start/Stop、电压电流/温度显示、28 位故障显示、心跳与状态查询。

**Architecture:** 三层垂直分割：`HDL_CAN.py` 物理层（参数化波特率/通道）→ `motor_protocol.py` 协议层（CAN ID 编解码、QTimer 调度、RX 派发）+ `motor_state.py` 数据模型 → `motor_widget.py` 单页 UI。`main.py` 作为薄壳。配置由 `config_manager.py` 加载，文件不存在时生成默认。

**Tech Stack:** Python 3.8+ / PyQt5 / qfluentwidgets / ControlCAN.dll (USB-CAN II)。pytest 协议层和配置层；pytest-qt 可选 widget 烟雾测试。

**Spec:** `docs/superpowers/specs/2026-05-09-motor-controller-rewrite-design.md`

**File Plan:**

| 文件 | 操作 | 职责 |
|---|---|---|
| `BMSDataType.py / FluentQtTest.py / FluentQtTest.ui / REG1K0100A2.py / group_poller.py / group_state.py / module_table.py / manual_widget.py / home_widget.py` | 删除 | 旧协议代码 |
| `build_folder.bat / build_nuitka.bat / build_nuitka_debug.bat / build_onefile.bat / make_package.bat / main.spec` | 删除 | 旧构建脚本 |
| `tests/test_group_poller.py / test_group_state.py / test_reg1k_group_helpers.py / test_reg1k_listeners.py / conftest.py` | 删除 | 旧测试 |
| `tests/test_config_manager.py` | 重写 | 新 schema 测试 |
| `tests/test_motor_protocol.py` | 新增 | 协议层测试 |
| `tests/test_motor_widget_smoke.py` | 新增（可选 CI 跳过） | UI 烟雾 |
| `motor_state.py` | 新增 | dataclass 数据模型 |
| `motor_protocol.py` | 新增 | CAN ID + 编解码 + 调度 + RX 派发 |
| `motor_widget.py` | 新增 | 单页 UI |
| `config_manager.py` | 重写 | 新字段 + 校验 |
| `chart_widget.py` | 重写 | 单 Y 轴双线（实际/设定 r/min） |
| `HDL_CAN.py` | 修改 | 构造参数化 baud/channel |
| `main.py` | 重写 | 单页壳 |
| `config.json` | 重写 | 新默认 |
| `build.py / build.bat / start.bat` | 重写 | 全英文输出 |
| `requirements.txt / requirements-dev.txt` | 精简 | 实际依赖 |
| `.gitignore` | 重写 | 加 dist/ build/ etc |
| `README.md` | 重写 | 新项目说明 |
| `.github/workflows/ci.yml` | 修改 | 跑新 pytest |
| `.git/` | 重新初始化 | 单 commit 历史 |

---

## Task 1: 删除旧代码与产物

**Files:**
- Delete: `BMSDataType.py`, `FluentQtTest.py`, `FluentQtTest.ui`, `REG1K0100A2.py`, `group_poller.py`, `group_state.py`, `module_table.py`, `manual_widget.py`, `home_widget.py`
- Delete: `build_folder.bat`, `build_nuitka.bat`, `build_nuitka_debug.bat`, `build_onefile.bat`, `make_package.bat`, `main.spec`
- Delete: `tests/test_group_poller.py`, `tests/test_group_state.py`, `tests/test_reg1k_group_helpers.py`, `tests/test_reg1k_listeners.py`, `tests/test_config_manager.py`, `tests/conftest.py`
- Delete dirs: `dist/`, `build/`, `release/`, `__pycache__/`, `tests/__pycache__/`

- [ ] **Step 1: 删除旧 Python 模块**

```bash
git rm -f BMSDataType.py FluentQtTest.py FluentQtTest.ui REG1K0100A2.py group_poller.py group_state.py module_table.py manual_widget.py home_widget.py
```

Expected: 9 files removed.

- [ ] **Step 2: 删除旧构建脚本**

```bash
git rm -f build_folder.bat build_nuitka.bat build_nuitka_debug.bat build_onefile.bat make_package.bat main.spec
```

- [ ] **Step 3: 删除旧测试（保留 tests/ 目录本身）**

```bash
git rm -f tests/test_group_poller.py tests/test_group_state.py tests/test_reg1k_group_helpers.py tests/test_reg1k_listeners.py tests/test_config_manager.py tests/conftest.py
```

- [ ] **Step 4: 清理产物目录**

```bash
rm -rf dist build release __pycache__ tests/__pycache__
```

- [ ] **Step 5: 提交**

```bash
git commit -m "chore: remove obsolete REG1K module code, tests, and build scripts

Clearing the way for the 250kW motor controller HMI rewrite.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 2: 重写 config_manager.py（TDD）

**Files:**
- Create: `tests/conftest.py`
- Create: `tests/test_config_manager.py`
- Modify (rewrite): `config_manager.py`

- [ ] **Step 1: 新建最小 conftest.py（仅 sys.path）**

```python
# tests/conftest.py
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
```

- [ ] **Step 2: 写第一个失败测试 — 文件不存在生成默认**

```python
# tests/test_config_manager.py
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
```

- [ ] **Step 3: 运行测试，确认失败**

```bash
pytest tests/test_config_manager.py::test_load_creates_default_when_missing -v
```

Expected: FAIL — `device_name` mismatch（旧默认是 `"REG1K0100A2 充电模块"`）。

- [ ] **Step 4: 重写 config_manager.py（最小实现）**

```python
# config_manager.py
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
```

- [ ] **Step 5: 运行测试，确认通过**

```bash
pytest tests/test_config_manager.py::test_load_creates_default_when_missing -v
```

Expected: PASS.

- [ ] **Step 6: 添加剩余测试**

```python
# 续 tests/test_config_manager.py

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
```

- [ ] **Step 7: 运行所有测试，确认通过**

```bash
pytest tests/test_config_manager.py -v
```

Expected: 8 passed.

- [ ] **Step 8: 提交**

```bash
git add config_manager.py tests/test_config_manager.py tests/conftest.py
git commit -m "feat(config): rewrite config_manager for motor HMI schema

Adds 12 motor-specific fields with validation: corrupt JSON falls
back to defaults without overwriting; out-of-range values fall
back per-field with stderr warnings.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 3: 创建 motor_state.py

**Files:**
- Create: `motor_state.py`

- [ ] **Step 1: 写实现（无独立测试，由 motor_protocol 间接覆盖）**

```python
# motor_state.py
"""Mutable runtime state for the motor controller HMI."""
from dataclasses import dataclass, field
from typing import Dict


# (key, 中文显示名) - 顺序不重要，UI 用 dict 查询
STATUS0_FLAGS1_BITS = [  # data[0] Bit7..Bit0
    ("bus_sw_oc",    "母线软件过流"),
    ("pa_sw_oc",     "A 相软件过流"),
    ("pb_sw_oc",     "B 相软件过流"),
    ("pc_sw_oc",     "C 相软件过流"),
    ("bus_hw_oc",    "母线硬件过流"),
    ("pa_hw_oc",     "A 相硬件过流"),
    ("pb_hw_oc",     "B 相硬件过流"),
    ("pc_hw_oc",     "C 相硬件过流"),
]

STATUS0_FLAGS4_BITS = [  # data[3] Bit7..Bit0；Bit1 保留
    ("ctrl_oc",      "控制器过流"),
    ("bus_ov",       "母线过压"),
    ("bus_uv",       "母线欠压"),
    ("power_protect","功率器件保护"),
    ("ctrl_ot",      "控制器过热"),
    ("motor_ot",     "电机过热"),
    ("_reserved_b1", None),
    ("bus_hw_ov",    "母线硬件过压"),
]

STATUS1_FLAGS1_BITS = [  # data[0] Bit7..Bit0
    ("ntc1_err",     "NTC1 错误"),
    ("ntc2_err",     "NTC2 错误"),
    ("ntc3_err",     "NTC3 错误"),
    ("ntc4_err",     "NTC4 错误"),
    ("vbus_err",     "VBus 错误"),
    ("ibus_err",     "IBus 错误"),
    ("ia_err",       "Ia 错误"),
    ("ib_err",       "Ib 错误"),
]

STATUS1_FLAGS2_BITS = [  # data[1] Bit7..Bit0；Bit2/3/4 保留
    ("ic_err",            "Ic 错误"),
    ("fault_temp1",       "Fault_temp1"),
    ("fault_temp2",       "Fault_temp2"),
    ("_reserved_b4", None),
    ("_reserved_b3", None),
    ("_reserved_b2", None),
    ("internal_overspeed","内部超速"),
    ("pos_sensor_err",    "位置传感器异常"),
]


def _all_flags_default() -> Dict[str, bool]:
    keys = []
    for table in (STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                  STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS):
        keys.extend(k for k, label in table if label is not None)
    return {k: False for k in keys}


@dataclass
class MotorState:
    set_rpm: int = 0
    actual_rpm: int = 0
    bus_voltage: int = 0
    bus_current: int = 0
    phase_current_a: int = 0
    phase_current_b: int = 0
    motor_temp_1: int = 0
    motor_temp_2: int = 0
    flags: Dict[str, bool] = field(default_factory=_all_flags_default)
    running: bool = False
    last_rx_status0_ts: float = 0.0
    last_rx_status1_ts: float = 0.0
    has_received: bool = False  # 第一帧到达后置 True，UI 用来切换 "— —" / 数值

    @property
    def active_faults(self):
        """返回当前激活的 (key, 中文名) 列表，仅包含有显示名的位。"""
        out = []
        for table in (STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                      STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS):
            for k, label in table:
                if label is not None and self.flags.get(k):
                    out.append((k, label))
        return out
```

- [ ] **Step 2: 提交**

```bash
git add motor_state.py
git commit -m "feat(state): add MotorState dataclass with 28 fault bit definitions

Defines the runtime data model and the static bit-to-label tables
for status 0/1 fault decoding. _reserved_* keys placeholder Bit1
of status0 byte4 and Bit2-4 of status1 byte2.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 4: motor_protocol.py — CAN ID 常量（TDD）

**Files:**
- Create: `tests/test_motor_protocol.py`
- Create: `motor_protocol.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_motor_protocol.py
import struct
import time

import pytest

from motor_protocol import (
    STATUS0_QUERY_ID, SPEED_CMD_ID, STATUS1_QUERY_ID,
    STATUS0_RESP_ID, STATUS1_RESP_ID,
)


def test_can_id_status0_query():
    assert STATUS0_QUERY_ID == 0x0C800101


def test_can_id_speed_cmd():
    assert SPEED_CMD_ID == 0x0C800102


def test_can_id_status1_query():
    assert STATUS1_QUERY_ID == 0x0C800103


def test_can_id_status0_resp():
    assert STATUS0_RESP_ID == 0x08002E01


def test_can_id_status1_resp():
    assert STATUS1_RESP_ID == 0x08002E02
```

- [ ] **Step 2: 运行测试，确认失败**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: FAIL — module not found.

- [ ] **Step 3: 创建 motor_protocol.py 最小实现**

```python
# motor_protocol.py
"""CAN frame encode/decode and scheduling for the 250kW motor protocol."""
import struct
import time
from typing import Callable, Optional

# Bit layout for 29-bit extended ID:
#   D28-D26  priority (3 bits)
#   D25-D13  receiver node id (13 bits)
#   D12-D8   sender node id (5 bits)
#   D7       data/status flag (1 bit, 0 = data)
#   D6-D0    msg_no (7 bits)

_CTRL_TO_MOTOR_BASE = (0b011 << 26) | (0x0400 << 13) | (0x01 << 8)
_MOTOR_TO_CTRL_BASE = (0b010 << 26) | (0x0001 << 13) | (0x0E << 8)

STATUS0_QUERY_ID = _CTRL_TO_MOTOR_BASE | 1   # 0x0C800101
SPEED_CMD_ID     = _CTRL_TO_MOTOR_BASE | 2   # 0x0C800102
STATUS1_QUERY_ID = _CTRL_TO_MOTOR_BASE | 3   # 0x0C800103

STATUS0_RESP_ID  = _MOTOR_TO_CTRL_BASE | 1   # 0x08002E01
STATUS1_RESP_ID  = _MOTOR_TO_CTRL_BASE | 2   # 0x08002E02

STATUS0_QUERY_PAYLOAD = b"\xF0\x0F"
STATUS1_QUERY_PAYLOAD = b"\xF2\x2F"
```

- [ ] **Step 4: 运行测试**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: 5 passed.

- [ ] **Step 5: 提交**

```bash
git add motor_protocol.py tests/test_motor_protocol.py
git commit -m "feat(protocol): add CAN ID constants for motor commands and responses

Computes 29-bit extended IDs from the protocol bit layout (priority |
receiver node | sender node | data flag | msg_no). Tested values match
the spec.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 5: motor_protocol.py — encode_speed（TDD）

**Files:**
- Modify: `tests/test_motor_protocol.py`
- Modify: `motor_protocol.py`

- [ ] **Step 1: 添加失败测试**

```python
# 续 tests/test_motor_protocol.py

from motor_protocol import encode_speed


def test_encode_speed_zero():
    assert encode_speed(0) == b"\x00\x00"


def test_encode_speed_positive():
    assert encode_speed(1500) == b"\x05\xDC"


def test_encode_speed_negative():
    # -1500 in two's complement (16-bit) = 0xFA24
    assert encode_speed(-1500) == b"\xFA\x24"


def test_encode_speed_clamps_high():
    assert encode_speed(99999) == b"\x7F\xFF"  # 32767


def test_encode_speed_clamps_low():
    assert encode_speed(-99999) == b"\x80\x00"  # -32768


def test_encode_speed_accepts_float():
    assert encode_speed(1500.7) == b"\x05\xDC"  # truncated to int
```

- [ ] **Step 2: 运行，确认失败**

```bash
pytest tests/test_motor_protocol.py::test_encode_speed_zero -v
```

Expected: FAIL — `encode_speed` not defined.

- [ ] **Step 3: 实现 encode_speed**

把下面这段追加到 `motor_protocol.py`：

```python
def encode_speed(rpm) -> bytes:
    """Encode an int16 r/min value as 2 bytes big-endian (two's complement)."""
    rpm = int(rpm)
    rpm = max(-32768, min(32767, rpm))
    raw = rpm & 0xFFFF
    return bytes([(raw >> 8) & 0xFF, raw & 0xFF])
```

- [ ] **Step 4: 运行所有 encode 测试**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: 11 passed.

- [ ] **Step 5: 提交**

```bash
git add motor_protocol.py tests/test_motor_protocol.py
git commit -m "feat(protocol): add encode_speed with two's complement and clamping

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 6: motor_protocol.py — decode_status0（TDD）

**Files:**
- Modify: `tests/test_motor_protocol.py`
- Modify: `motor_protocol.py`

- [ ] **Step 1: 添加失败测试**

```python
# 续 tests/test_motor_protocol.py

from motor_protocol import decode_status0


def test_decode_status0_normal():
    # flags1=0, rpm=1862 (0x0746), flags4=0, volt=524 (0x020C), curr=138 (0x008A)
    data = bytes([0x00, 0x07, 0x46, 0x00, 0x02, 0x0C, 0x00, 0x8A])
    rpm, volt, curr, f1, f4 = decode_status0(data)
    assert rpm == 1862
    assert volt == 524
    assert curr == 138
    assert f1 == 0
    assert f4 == 0


def test_decode_status0_negative_rpm():
    # rpm = -1952 in two's complement = 0xF860
    data = bytes([0x00, 0xF8, 0x60, 0x00, 0x00, 0x00, 0x00, 0x00])
    rpm, *_ = decode_status0(data)
    assert rpm == -1952


def test_decode_status0_flags1():
    # 0b10000001 -> Bit7=bus_sw_oc, Bit0=pc_hw_oc
    data = bytes([0b10000001, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    _, _, _, f1, _ = decode_status0(data)
    assert f1 == 0x81


def test_decode_status0_rejects_short():
    with pytest.raises(ValueError):
        decode_status0(b"\x00\x01\x02")
```

- [ ] **Step 2: 运行，确认失败**

```bash
pytest tests/test_motor_protocol.py::test_decode_status0_normal -v
```

Expected: FAIL.

- [ ] **Step 3: 实现 decode_status0**

追加到 `motor_protocol.py`：

```python
def decode_status0(data: bytes):
    """Returns (rpm, bus_voltage, bus_current, flags1_byte, flags4_byte)."""
    if len(data) < 8:
        raise ValueError(f"status0 payload too short: {len(data)}")
    flags1 = data[0]
    rpm = struct.unpack(">h", data[1:3])[0]
    flags4 = data[3]
    volt = struct.unpack(">h", data[4:6])[0]
    curr = struct.unpack(">h", data[6:8])[0]
    return rpm, volt, curr, flags1, flags4
```

- [ ] **Step 4: 运行测试**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: 15 passed.

- [ ] **Step 5: 提交**

```bash
git add motor_protocol.py tests/test_motor_protocol.py
git commit -m "feat(protocol): add decode_status0 for rpm/voltage/current/faults

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 7: motor_protocol.py — decode_status1（TDD）

**Files:**
- Modify: `tests/test_motor_protocol.py`
- Modify: `motor_protocol.py`

- [ ] **Step 1: 添加失败测试**

```python
# 续 tests/test_motor_protocol.py

from motor_protocol import decode_status1


def test_decode_status1_normal():
    # flags1=0, flags2=0, ia=93 (0x005D), ib=91 (0x005B), t1=78, t2=76
    data = bytes([0x00, 0x00, 0x00, 0x5D, 0x00, 0x5B, 0x4E, 0x4C])
    ia, ib, t1, t2, f1, f2 = decode_status1(data)
    assert ia == 93
    assert ib == 91
    assert t1 == 78
    assert t2 == 76
    assert f1 == 0 and f2 == 0


def test_decode_status1_flags():
    data = bytes([0xFF, 0xC3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
    _, _, _, _, f1, f2 = decode_status1(data)
    assert f1 == 0xFF
    assert f2 == 0xC3


def test_decode_status1_rejects_short():
    with pytest.raises(ValueError):
        decode_status1(b"\x00")
```

- [ ] **Step 2: 运行，确认失败**

```bash
pytest tests/test_motor_protocol.py::test_decode_status1_normal -v
```

Expected: FAIL.

- [ ] **Step 3: 实现 decode_status1**

追加到 `motor_protocol.py`：

```python
def decode_status1(data: bytes):
    """Returns (ia, ib, motor_temp_1, motor_temp_2, flags1_byte, flags2_byte)."""
    if len(data) < 8:
        raise ValueError(f"status1 payload too short: {len(data)}")
    flags1 = data[0]
    flags2 = data[1]
    ia = struct.unpack(">h", data[2:4])[0]
    ib = struct.unpack(">h", data[4:6])[0]
    t1 = data[6]
    t2 = data[7]
    return ia, ib, t1, t2, flags1, flags2
```

- [ ] **Step 4: 运行所有测试**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: 18 passed.

- [ ] **Step 5: 提交**

```bash
git add motor_protocol.py tests/test_motor_protocol.py
git commit -m "feat(protocol): add decode_status1 for phase current/temperature/faults

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 8: motor_protocol.py — MotorProtocol 类（TDD）

**Files:**
- Modify: `tests/test_motor_protocol.py`
- Modify: `motor_protocol.py`

- [ ] **Step 1: 在测试文件顶部添加 fakes**

```python
# 续 tests/test_motor_protocol.py（紧跟现有 import）

class FakeCAN:
    def __init__(self):
        self.sent = []  # list of (channel, can_id, bytes)

    def send_data(self, channel, can_id, data):
        self.sent.append((channel, can_id, bytes(data)))


class FakeMsg:
    def __init__(self, can_id, data):
        self.can_id = can_id
        self.data = bytes(data)
```

- [ ] **Step 2: 添加失败测试**

```python
# 续 tests/test_motor_protocol.py

from motor_state import MotorState
from motor_protocol import MotorProtocol


def test_send_speed_writes_correct_id_and_payload():
    fc = FakeCAN()
    state = MotorState()
    p = MotorProtocol(can=fc, state=state, channel=0)
    p.send_speed_setpoint(2000)
    assert fc.sent == [(0, SPEED_CMD_ID, b"\x07\xD0")]


def test_send_speed_uses_configured_channel():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=1)
    p.send_speed_setpoint(0)
    assert fc.sent[0][0] == 1


def test_send_query0_payload():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=0)
    p.send_query0()
    assert fc.sent == [(0, STATUS0_QUERY_ID, b"\xF0\x0F")]


def test_send_query1_payload():
    fc = FakeCAN()
    p = MotorProtocol(can=fc, state=MotorState(), channel=0)
    p.send_query1()
    assert fc.sent == [(0, STATUS1_QUERY_ID, b"\xF2\x2F")]


def test_dispatch_unknown_id_does_not_change_state():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    p.on_rx(FakeMsg(0xDEADBEEF, b"\x00" * 8))
    assert state.actual_rpm == 0
    assert state.has_received is False


def test_dispatch_status0_updates_state_and_timestamp():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0x00, 0x07, 0x46, 0b01000000, 0x02, 0x0C, 0x00, 0x8A])
    before = time.time()
    p.on_rx(FakeMsg(STATUS0_RESP_ID, data))
    assert state.actual_rpm == 1862
    assert state.bus_voltage == 524
    assert state.bus_current == 138
    assert state.flags["bus_ov"] is True
    assert state.flags["ctrl_oc"] is False
    assert state.last_rx_status0_ts >= before
    assert state.has_received is True


def test_dispatch_status1_updates_state():
    state = MotorState()
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0b10000000, 0b01000000, 0x00, 0x5D, 0x00, 0x5B, 0x4E, 0x4C])
    p.on_rx(FakeMsg(STATUS1_RESP_ID, data))
    assert state.phase_current_a == 93
    assert state.phase_current_b == 91
    assert state.motor_temp_1 == 78
    assert state.motor_temp_2 == 76
    assert state.flags["ntc1_err"] is True
    assert state.flags["fault_temp1"] is True


def test_dispatch_clears_old_flags():
    state = MotorState()
    state.flags["bus_ov"] = True
    p = MotorProtocol(can=FakeCAN(), state=state, channel=0)
    data = bytes([0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])  # all zero
    p.on_rx(FakeMsg(STATUS0_RESP_ID, data))
    assert state.flags["bus_ov"] is False
```

- [ ] **Step 3: 运行，确认失败**

```bash
pytest tests/test_motor_protocol.py::test_send_speed_writes_correct_id_and_payload -v
```

Expected: FAIL — `MotorProtocol` not defined.

- [ ] **Step 4: 实现 MotorProtocol 类**

追加到 `motor_protocol.py`：

```python
from motor_state import (
    MotorState,
    STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
    STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS,
)


def _apply_byte_flags(flags_dict, byte_val: int, bit_table):
    """Bit table is in Bit7..Bit0 order; apply to flags_dict."""
    for i, (key, label) in enumerate(bit_table):
        bit_index = 7 - i
        flags_dict[key] = bool((byte_val >> bit_index) & 1)


class MotorProtocol:
    """Encodes outgoing commands and decodes incoming status frames into MotorState.

    Pure logic class; timer wiring lives in MotorWidget.
    """

    def __init__(self, can, state: MotorState, channel: int = 0):
        self._can = can
        self._state = state
        self._channel = channel

    def send_speed_setpoint(self, rpm: int) -> None:
        self._can.send_data(self._channel, SPEED_CMD_ID, encode_speed(rpm))

    def send_query0(self) -> None:
        self._can.send_data(self._channel, STATUS0_QUERY_ID, STATUS0_QUERY_PAYLOAD)

    def send_query1(self) -> None:
        self._can.send_data(self._channel, STATUS1_QUERY_ID, STATUS1_QUERY_PAYLOAD)

    def on_rx(self, msg) -> None:
        cid = msg.can_id & 0x1FFFFFFF
        if cid == STATUS0_RESP_ID:
            self._handle_status0(msg.data)
        elif cid == STATUS1_RESP_ID:
            self._handle_status1(msg.data)

    def _handle_status0(self, data: bytes) -> None:
        try:
            rpm, volt, curr, f1, f4 = decode_status0(data)
        except ValueError:
            return
        s = self._state
        s.actual_rpm = rpm
        s.bus_voltage = volt
        s.bus_current = curr
        _apply_byte_flags(s.flags, f1, STATUS0_FLAGS1_BITS)
        _apply_byte_flags(s.flags, f4, STATUS0_FLAGS4_BITS)
        s.last_rx_status0_ts = time.time()
        s.has_received = True

    def _handle_status1(self, data: bytes) -> None:
        try:
            ia, ib, t1, t2, f1, f2 = decode_status1(data)
        except ValueError:
            return
        s = self._state
        s.phase_current_a = ia
        s.phase_current_b = ib
        s.motor_temp_1 = t1
        s.motor_temp_2 = t2
        _apply_byte_flags(s.flags, f1, STATUS1_FLAGS1_BITS)
        _apply_byte_flags(s.flags, f2, STATUS1_FLAGS2_BITS)
        s.last_rx_status1_ts = time.time()
        s.has_received = True
```

- [ ] **Step 5: 运行所有测试**

```bash
pytest tests/test_motor_protocol.py -v
```

Expected: 26 passed.

- [ ] **Step 6: 提交**

```bash
git add motor_protocol.py tests/test_motor_protocol.py
git commit -m "feat(protocol): add MotorProtocol class for TX/RX dispatch

Bridges CANDev <-> MotorState. Pure logic, no Qt dependency. Timer
wiring belongs to MotorWidget.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 9: HDL_CAN.py — 参数化波特率与通道

**Files:**
- Modify: `HDL_CAN.py`

- [ ] **Step 1: 修改 CANDev 构造函数与 open_device**

打开 `HDL_CAN.py`，把 `CANDev.__init__` 改为接收 baud + channel：

```python
# 替换 HDL_CAN.py 中的 CANDev 类（保留其他结构体定义和 send_data/read_ch* 接口签名不变）

# 已知 ZLG USB-CAN II 时序参数表
_BAUD_TIMINGS = {
    125000:  (0x03, 0x1C),
    250000:  (0x01, 0x1C),
    500000:  (0x00, 0x1C),
    1000000: (0x00, 0x14),
}


class CANDev:
    def __init__(self, baud_rate: int = 500000, channel: int = 0):
        if baud_rate not in _BAUD_TIMINGS:
            raise ValueError(f"unsupported baud_rate {baud_rate}")
        if channel not in (0, 1):
            raise ValueError(f"invalid channel {channel}")
        self._baud_rate = baud_rate
        self._channel = channel
        self.CanDLLName = "./ControlCAN.dll"
        self.canDLL = windll.LoadLibrary("./ControlCAN.dll")
        self.VCI_USBCAN2 = 4
        self.STATUS_OK = 1
        self.VCI_INIT_CONFIG = VCI_INIT_CONFIG
        self.isCanOpen = False
        self.rx_vci_can_obj = VCI_CAN_OBJ_ARRAY(2500)

    def open_device(self) -> bool:
        ret = self.canDLL.VCI_OpenDevice(self.VCI_USBCAN2, 0, 0)
        if ret != self.STATUS_OK:
            print("VCI_OpenDevice failed")
            return False

        t0, t1 = _BAUD_TIMINGS[self._baud_rate]
        self.vci_initconfig = VCI_INIT_CONFIG(0x80000008, 0xFFFFFFFF, 0,
                                              0, t0, t1, 0)
        ret = self.canDLL.VCI_InitCAN(VCI_USBCAN2, 0, self._channel,
                                       byref(self.vci_initconfig))
        if ret != STATUS_OK:
            print(f"VCI_InitCAN ch{self._channel} failed")
            return False

        ret = self.canDLL.VCI_StartCAN(VCI_USBCAN2, 0, self._channel)
        if ret != STATUS_OK:
            print(f"VCI_StartCAN ch{self._channel} failed")
            return False

        self.isCanOpen = True
        return True

    def close_device(self):
        self.canDLL.VCI_CloseDevice(VCI_USBCAN2, 0)
        self.isCanOpen = False

    def send_data(self, channel: int, can_id: int, data: bytes):
        if not self.isCanOpen:
            return
        if channel not in (0, 1):
            return
        can_id = can_id & 0x1FFFFFFF
        externFlag = 1 if can_id > 0x7FF else 0
        ubyte_array = c_ubyte * len(data)
        bytes_data = ubyte_array(*data)
        ubyte_3array = c_ubyte * 3
        reserved = ubyte_3array(0, 0, 0)
        vci_can_obj = VCI_CAN_OBJ(can_id, 0, 0, 1, 0, externFlag,
                                   len(data), bytes_data, reserved)
        ret = self.canDLL.VCI_Transmit(VCI_USBCAN2, 0, channel,
                                        byref(vci_can_obj), 1)
        if ret != STATUS_OK:
            print(f"VCI_Transmit ch{channel + 1} failed")

    def send_data_ch1(self, can_id: int, data: bytes):
        self.send_data(0, can_id, data)

    def send_data_ch2(self, can_id: int, data: bytes):
        self.send_data(1, can_id, data)

    def read_ch(self, channel: int):
        ret = self.canDLL.VCI_Receive(VCI_USBCAN2, 0, channel,
                                       byref(self.rx_vci_can_obj.ADDR), 2500, 0)
        msgs = []
        if ret > 0:
            for i in range(ret):
                m = CANMsg()
                m.can_id = int(self.rx_vci_can_obj.STRUCT_ARRAY[i].ID)
                m.data = bytes(list(self.rx_vci_can_obj.STRUCT_ARRAY[i].Data))
                msgs.append(m)
        return msgs, ret

    def read_ch1(self):
        return self.read_ch(0)

    def read_ch2(self):
        return self.read_ch(1)

    def findUsbDevice2(self):
        pInfoArrayType = VCI_BOARD_INFO * 50
        pInfoArray = pInfoArrayType()
        return self.canDLL.VCI_FindUsbDevice2(pInfoArray)
```

> 注意：去掉了原有的 `print('调用 VCI_OpenDevice成功')` 等中文。原 `open_device` 同时初始化两个通道——新版本只初始化构造时指定的那一个，其余原行为保留。

- [ ] **Step 2: 静态导入校验**

```bash
python -c "import HDL_CAN; print(HDL_CAN.CANDev.__init__.__doc__ or 'OK')"
```

Expected: `OK`（没异常即通过——DLL 加载在 Windows 下成功，Linux 下会失败但本项目仅 Windows）。

- [ ] **Step 3: 提交**

```bash
git add HDL_CAN.py
git commit -m "refactor(can): parameterize baud rate and channel in CANDev

Default 500kbps on channel 0. Replaces hard-coded 125k dual-channel
init. Logs translated to English to avoid Windows console encoding
issues.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 10: chart_widget.py — 重写为 SpeedChart

**Files:**
- Modify (rewrite): `chart_widget.py`

- [ ] **Step 1: 完全重写 chart_widget.py**

```python
# chart_widget.py
"""Single-Y-axis dual-line speed chart for the motor HMI.

Lines:
  - actual rpm (solid)
  - setpoint rpm (dashed)
"""
from collections import deque

from PyQt5.QtCore import Qt, QRect, QRectF
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                              QVBoxLayout, QWidget)
from qfluentwidgets import (CaptionLabel, CheckBox, FluentIcon as FIF,
                             StrongBodyLabel, ToolButton, isDarkTheme)

_ACTUAL_HEX = "#60a5fa"   # blue
_SET_HEX    = "#c084fc"   # purple


def _fmt_rpm(val: float) -> str:
    if abs(val) >= 1000:
        return f"{val/1000:.1f}k"
    return str(int(val))


class _ChartCanvas(QWidget):
    _LM = 56
    _RM = 12
    _TM = 16
    _BM = 28
    _TICKS = 4

    def __init__(self, chart: "SpeedChart", parent=None):
        super().__init__(parent)
        self._c = chart
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, _ev):
        dark = isDarkTheme()
        bg = QColor(22, 22, 38) if dark else QColor(247, 247, 252)
        grid_c = QColor(48, 48, 75) if dark else QColor(215, 215, 230)
        axis_c = QColor(148, 186, 252) if dark else QColor(59, 130, 246)
        tick_c = QColor(110, 110, 155) if dark else QColor(140, 140, 170)

        W, H = self.width(), self.height()
        lm, rm, tm, bm = self._LM, self._RM, self._TM, self._BM
        pw = W - lm - rm
        ph = H - tm - bm
        px, py = lm, tm

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        painter.fillRect(self.rect(), bg)
        border = QColor(55, 55, 85) if dark else QColor(200, 200, 220)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 6, 6)

        font8 = QFont("Consolas", 8)
        painter.setFont(font8)

        c = self._c
        y_min, y_max = c._y_min, c._y_max
        span = max(y_max - y_min, 1.0)

        # Horizontal grid + Y ticks (with 0 line emphasized when range covers it)
        for i in range(self._TICKS + 1):
            frac = i / self._TICKS
            y = int(py + ph * (1.0 - frac))
            painter.setPen(QPen(grid_c, 1, Qt.DashLine))
            painter.drawLine(px, y, px + pw, y)
            label = _fmt_rpm(y_min + span * frac)
            painter.setPen(axis_c)
            painter.drawText(0, y - 7, lm - 4, 14,
                              Qt.AlignRight | Qt.AlignVCenter, label)

        # X tick labels
        ws = c.WINDOW_SECONDS
        for frac, lbl in [(0.0, f"-{ws}s"), (0.5, f"-{ws // 2}s"), (1.0, "0s")]:
            x = px + int(frac * pw)
            painter.setPen(tick_c)
            painter.drawText(x - 22, py + ph + 4, 44, 20,
                              Qt.AlignCenter, lbl)

        # Y axis unit
        font_unit = QFont("Microsoft YaHei", 8)
        font_unit.setBold(True)
        painter.setFont(font_unit)
        painter.setPen(axis_c)
        painter.drawText(0, 1, lm, 12, Qt.AlignCenter, "r/min")
        painter.setFont(font8)

        painter.setClipRect(QRect(px, py, pw, ph))

        self._draw_line(painter, c._actual_data, c._show_actual,
                         _ACTUAL_HEX, y_min, span, px, py, pw, ph,
                         c._max_points, dashed=False)
        self._draw_line(painter, c._set_data, c._show_set,
                         _SET_HEX, y_min, span, px, py, pw, ph,
                         c._max_points, dashed=True)

        if c._paused:
            painter.setClipping(False)
            painter.fillRect(self.rect(), QColor(0, 0, 0, 60))
            tag_w, tag_h = 90, 26
            tag_x = W - rm - tag_w - 4
            tag_y = py + 6
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(251, 146, 60, 200))
            painter.drawRoundedRect(QRectF(tag_x, tag_y, tag_w, tag_h), 4, 4)
            font_tag = QFont("Microsoft YaHei", 9)
            font_tag.setBold(True)
            painter.setFont(font_tag)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(int(tag_x), int(tag_y), tag_w, tag_h,
                              Qt.AlignCenter, "Paused")

        painter.end()

    @staticmethod
    def _draw_line(p, data, visible, color_hex, y_min, span,
                    px, py, pw, ph, cap, dashed):
        if not visible or len(data) < 2:
            return
        pts = list(data)
        n = len(pts)
        path = QPainterPath()
        first = True
        for j, val in enumerate(pts):
            xf = (cap - n + j) / max(cap - 1, 1)
            yf = max(0.0, min(1.0, (val - y_min) / span))
            xp = px + xf * pw
            yp = py + ph * (1.0 - yf)
            if first:
                path.moveTo(xp, yp)
                first = False
            else:
                path.lineTo(xp, yp)
        style = Qt.DashLine if dashed else Qt.SolidLine
        p.setPen(QPen(QColor(color_hex), 2, style, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)


class _LegendItem(QWidget):
    def __init__(self, label, color_hex, dashed=False, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        indicator = QLabel()
        indicator.setFixedSize(20, 4)
        if dashed:
            indicator.setStyleSheet(
                f"background:transparent;"
                f"border-top:2px dashed {color_hex};"
            )
        else:
            indicator.setStyleSheet(
                f"background:{color_hex};border-radius:1px;")
        self._cb = CheckBox(label)
        self._cb.setChecked(True)
        h.addWidget(indicator)
        h.addWidget(self._cb)

    @property
    def checked(self):
        return self._cb.isChecked()

    def set_value(self, text):
        base = self._cb.text().split("  ")[0]
        self._cb.setText(f"{base}  {text}")

    def connect_toggle(self, slot):
        self._cb.stateChanged.connect(slot)


class SpeedChart(QFrame):
    """Realtime dual-line speed chart. y_min/y_max set the Y-axis range."""

    WINDOW_SECONDS = 60
    _PUSH_MS = 150

    def __init__(self, y_min: float = 0.0, y_max: float = 3000.0,
                 window_seconds: int = 60, parent=None):
        super().__init__(parent)
        self.WINDOW_SECONDS = int(window_seconds)
        cap = max(int(self.WINDOW_SECONDS * 1000 / self._PUSH_MS), 2)
        self._max_points = cap
        self._actual_data = deque(maxlen=cap)
        self._set_data = deque(maxlen=cap)
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        self._show_actual = True
        self._show_set = True
        self._paused = False
        self.setFrameShape(QFrame.NoFrame)
        self._build_ui()

    def push(self, actual: float, setpoint: float):
        if self._paused:
            return
        self._actual_data.append(float(actual))
        self._set_data.append(float(setpoint))
        self._canvas.update()
        self._actual_leg.set_value(f"{actual:.0f} r/min")
        self._set_leg.set_value(f"{setpoint:.0f} r/min")

    def set_y_range(self, y_min: float, y_max: float):
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        self._canvas.update()

    def _build_ui(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.addWidget(StrongBodyLabel("转速曲线"))
        hdr.addStretch()
        hdr.addWidget(CaptionLabel(f"窗口 {self.WINDOW_SECONDS} s"))
        self._pause_btn = ToolButton(FIF.PAUSE, self)
        self._pause_btn.setToolTip("Pause / Resume")
        self._pause_btn.setFixedSize(28, 28)
        self._pause_btn.clicked.connect(self._toggle_pause)
        hdr.addWidget(self._pause_btn)
        v.addLayout(hdr)

        self._actual_leg = _LegendItem("实际转速", _ACTUAL_HEX, dashed=False)
        self._set_leg = _LegendItem("设定转速", _SET_HEX, dashed=True)
        self._actual_leg.connect_toggle(
            lambda s: self._toggle("actual", s == Qt.Checked))
        self._set_leg.connect_toggle(
            lambda s: self._toggle("set", s == Qt.Checked))
        legend = QHBoxLayout()
        legend.setSpacing(20)
        legend.addWidget(self._actual_leg)
        legend.addWidget(self._set_leg)
        legend.addStretch()
        v.addLayout(legend)

        self._canvas = _ChartCanvas(self, self)
        v.addWidget(self._canvas, stretch=1)

    def _toggle(self, series, show):
        if series == "actual":
            self._show_actual = show
        elif series == "set":
            self._show_set = show
        self._canvas.update()

    def _toggle_pause(self):
        self._paused = not self._paused
        self._pause_btn.setIcon(FIF.PLAY if self._paused else FIF.PAUSE)
        self._canvas.update()
```

- [ ] **Step 2: 提交**

```bash
git add chart_widget.py
git commit -m "refactor(chart): rewrite RealtimeChart as SpeedChart for motor HMI

Single Y-axis r/min, dual lines (actual solid + setpoint dashed),
configurable window seconds, pause toggle. Drops module dropdown
and power-area-fill from the previous group-controller version.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 11: motor_widget.py — 顶部条 + 读数卡片骨架

**Files:**
- Create: `motor_widget.py`

- [ ] **Step 1: 创建文件，顶部条 + 4 卡片读数 + 占位**

```python
# motor_widget.py
"""Single-page motor controller widget."""
import time

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                              QSpinBox, QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, FluentIcon as FIF,
                             IconInfoBadge, InfoBar, InfoBarPosition,
                             InfoLevel, MessageBox, PrimaryPushButton,
                             PushButton, StrongBodyLabel, TitleLabel,
                             ToggleButton)

from chart_widget import SpeedChart
from config_manager import AppConfig
from motor_protocol import MotorProtocol
from motor_state import (MotorState, STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                          STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS)


class _Metric(QFrame):
    """Caption + big value card."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setStyleSheet(
            "#MetricCard{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;padding:6px;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(2)
        self._cap = CaptionLabel(title, self)
        self._val = StrongBodyLabel("— —", self)
        v.addWidget(self._cap)
        v.addWidget(self._val)

    def set_value(self, text: str):
        self._val.setText(text)


class MotorWidget(QFrame):
    """Single-page widget for the 250kW motor controller."""

    def __init__(self, can_device, config: AppConfig, parent=None):
        super().__init__(parent)
        self.setObjectName("MotorWidget")
        self._can = can_device
        self._cfg = config
        self._state = MotorState()
        self._protocol = MotorProtocol(
            can=self._can, state=self._state, channel=config.can_channel)
        self._prev_active_keys: set = set()  # for fault InfoBar trigger

        self._build_ui()
        self._wire_signals()
        self._build_timers()
        self._set_disconnected_state()

    # -- UI build --------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addLayout(self._build_top_bar())
        root.addLayout(self._build_metric_row())

        # body row: chart on left, control panel on right
        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(self._build_chart(), stretch=3)
        body.addWidget(self._build_control_panel(), stretch=0)
        root.addLayout(body, stretch=1)

        root.addWidget(self._build_fault_grid())

    def _build_top_bar(self):
        h = QHBoxLayout()
        self.btn_can = ToggleButton("打开 CAN", self)
        h.addWidget(self.btn_can)
        h.addWidget(BodyLabel("CAN1", self))
        self.bdg_can = IconInfoBadge.info(FIF.WIFI, parent=self)
        h.addWidget(self.bdg_can)
        h.addWidget(BodyLabel("链路", self))
        self.bdg_link = IconInfoBadge.info(FIF.LINK, parent=self)
        h.addWidget(self.bdg_link)
        h.addStretch()
        h.addWidget(StrongBodyLabel(self._cfg.device_name, self))
        return h

    def _build_metric_row(self):
        g = QGridLayout()
        g.setSpacing(8)
        self.m_volt = _Metric("母线电压 (V)")
        self.m_curr = _Metric("母线电流 (A)")
        self.m_phase = _Metric("相电流 Ia / Ib (A)")
        self.m_temp = _Metric("电机温度 T1 / T2 (℃)")
        g.addWidget(self.m_volt, 0, 0)
        g.addWidget(self.m_curr, 0, 1)
        g.addWidget(self.m_phase, 0, 2)
        g.addWidget(self.m_temp, 0, 3)
        for i in range(4):
            g.setColumnStretch(i, 1)
        return g

    def _build_chart(self):
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else 0
        self.chart = SpeedChart(
            y_min=smin,
            y_max=self._cfg.speed_max,
            window_seconds=self._cfg.chart_window_seconds,
            parent=self,
        )
        return self.chart

    def _build_control_panel(self):
        panel = QFrame(self)
        panel.setObjectName("ControlPanel")
        panel.setMinimumWidth(280)
        panel.setMaximumWidth(320)
        panel.setStyleSheet(
            "#ControlPanel{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(8)

        v.addWidget(CaptionLabel("实际转速 (r/min)", panel))
        self.lbl_actual = TitleLabel("0", panel)
        big = QFont(self.lbl_actual.font())
        big.setPointSize(36)
        big.setBold(True)
        self.lbl_actual.setFont(big)
        self.lbl_actual.setAlignment(Qt.AlignCenter)
        v.addWidget(self.lbl_actual)

        v.addSpacing(6)
        v.addWidget(CaptionLabel("设定转速 (r/min)", panel))
        row = QHBoxLayout()
        self.spn_set = QSpinBox(panel)
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else 0
        self.spn_set.setRange(smin, self._cfg.speed_max)
        self.spn_set.setSingleStep(10)
        self.spn_set.setValue(0)
        self.btn_set = PushButton("Set", panel)
        row.addWidget(self.spn_set, stretch=1)
        row.addWidget(self.btn_set)
        v.addLayout(row)

        self.lbl_setpoint = CaptionLabel("当前生效: 0 r/min", panel)
        v.addWidget(self.lbl_setpoint)

        v.addSpacing(6)
        self.btn_start = PrimaryPushButton(FIF.PLAY, " Start", panel)
        self.btn_stop = PushButton(FIF.PAUSE, " Stop", panel)
        v.addWidget(self.btn_start)
        v.addWidget(self.btn_stop)

        self.lbl_run_state = CaptionLabel("状态: 停机", panel)
        v.addWidget(self.lbl_run_state)
        v.addStretch()
        return panel

    def _build_fault_grid(self):
        wrap = QFrame(self)
        wrap.setObjectName("FaultBox")
        wrap.setStyleSheet(
            "#FaultBox{background:#fafbfd;border:1px solid #d6dee9;"
            "border-radius:8px;}")
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(4)
        outer.addWidget(StrongBodyLabel("故障状态", wrap))

        grid = QGridLayout()
        grid.setSpacing(6)
        self._fault_badges = {}  # key -> IconInfoBadge

        all_bits = []
        all_bits += [(k, lbl) for k, lbl in STATUS0_FLAGS1_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS0_FLAGS4_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS1_FLAGS1_BITS if lbl]
        all_bits += [(k, lbl) for k, lbl in STATUS1_FLAGS2_BITS if lbl]

        cols = 5
        for idx, (key, label) in enumerate(all_bits):
            row = idx // cols
            col = idx % cols
            cell = QHBoxLayout()
            cell.setSpacing(4)
            badge = IconInfoBadge.info(FIF.RING, parent=wrap)
            self._fault_badges[key] = badge
            cell.addWidget(badge)
            cell.addWidget(BodyLabel(label, wrap), stretch=1)
            holder = QFrame(wrap)
            holder.setLayout(cell)
            grid.addWidget(holder, row, col)
        outer.addLayout(grid)
        return wrap

    # -- timers / signals (filled in Task 14) ---------------------------

    def _wire_signals(self):
        pass  # filled in Task 14

    def _build_timers(self):
        pass  # filled in Task 14

    def _set_disconnected_state(self):
        self.btn_can.setText("打开 CAN")
        self.spn_set.setEnabled(False)
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.bdg_can.setLevel(InfoLevel.INFOAMTION)
        self.bdg_link.setLevel(InfoLevel.INFOAMTION)
```

- [ ] **Step 2: 静态导入校验**

```bash
python -c "import motor_widget; print('OK')"
```

Expected: `OK`（PyQt 与 qfluentwidgets 已经在 requirements 里）。

- [ ] **Step 3: 提交**

```bash
git add motor_widget.py
git commit -m "feat(ui): scaffold MotorWidget with top bar, metrics, chart, controls, faults

Layout-only scaffold; signals/timers/state lifecycle filled in Task 14.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 12: motor_widget.py — 信号绑定与控制逻辑

**Files:**
- Modify: `motor_widget.py`

- [ ] **Step 1: 替换 `_wire_signals` 占位实现**

把 `motor_widget.py` 里的 `def _wire_signals(self): pass` 替换成：

```python
    def _wire_signals(self):
        self.btn_can.clicked.connect(self._toggle_can)
        self.btn_set.clicked.connect(self._on_set_clicked)
        self.btn_start.clicked.connect(self._on_start_clicked)
        self.btn_stop.clicked.connect(self._on_stop_clicked)

    def _toggle_can(self):
        if self.btn_can.isChecked():
            if self._can.open_device():
                self.btn_can.setText("关闭 CAN")
                self._set_connected_state()
                self._start_timers()
            else:
                self.btn_can.setChecked(False)
                InfoBar.error(
                    title="CAN 打开失败",
                    content="请检查 USB-CAN 设备是否插入",
                    orient=Qt.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP_RIGHT,
                    duration=4000,
                    parent=self,
                )
        else:
            self._teardown_can(reason=None)

    def _set_connected_state(self):
        self.spn_set.setEnabled(False)  # only enabled while running
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.bdg_can.setLevel(InfoLevel.SUCCESS)
        self.bdg_link.setLevel(InfoLevel.INFOAMTION)

    def _on_set_clicked(self):
        v = int(self.spn_set.value())
        smin = -self._cfg.speed_max if self._cfg.allow_negative_speed else self._cfg.speed_min_setpoint
        smax = self._cfg.speed_max
        if v < smin or v > smax:
            InfoBar.warning(
                title="转速越界",
                content=f"允许范围 [{smin}, {smax}]",
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=3000,
                parent=self,
            )
            return
        self._state.set_rpm = v

    def _on_start_clicked(self):
        # Start always pulls setpoint up to speed_min_setpoint
        v = self._cfg.speed_min_setpoint
        self._state.set_rpm = v
        self.spn_set.blockSignals(True)
        self.spn_set.setValue(v)
        self.spn_set.blockSignals(False)
        self._state.running = True
        self.spn_set.setEnabled(True)
        self.btn_set.setEnabled(True)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

    def _on_stop_clicked(self):
        # 1) flip running off, zero set_rpm and SpinBox
        self._state.running = False
        self._state.set_rpm = 0
        self.spn_set.blockSignals(True)
        self.spn_set.setValue(0)
        self.spn_set.blockSignals(False)
        # 2) immediately send two zero-speed frames
        self._protocol.send_speed_setpoint(0)
        QApplication.processEvents()
        self._protocol.send_speed_setpoint(0)
        # 3) disable Set/SpinBox; Start re-enabled
        self.spn_set.setEnabled(False)
        self.btn_set.setEnabled(False)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
```

- [ ] **Step 2: 静态导入**

```bash
python -c "import motor_widget; print('OK')"
```

Expected: `OK`.

- [ ] **Step 3: 提交**

```bash
git add motor_widget.py
git commit -m "feat(ui): wire Set/Start/Stop and CAN toggle in MotorWidget

Stop sends two zero-speed frames separated by processEvents to
prevent USB-CAN driver coalescing. Start always forces set_rpm
to speed_min_setpoint per spec.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 13: motor_widget.py — 定时器与生命周期

**Files:**
- Modify: `motor_widget.py`

- [ ] **Step 1: 替换 `_build_timers` 与添加 `_start_timers / _teardown_can / _pump_rx / _refresh_ui / _check_link / closeEvent`**

把 `_build_timers` 占位替换为下面的代码块（追加新方法到类末尾）：

```python
    def _build_timers(self):
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(self._cfg.heartbeat_interval_ms)
        self._heartbeat_timer.timeout.connect(self._on_heartbeat)

        self._query_timer = QTimer(self)
        self._query_timer.setInterval(self._cfg.query_interval_ms)
        self._query_timer.timeout.connect(self._on_query)

        self._rx_pump_timer = QTimer(self)
        self._rx_pump_timer.setInterval(self._cfg.rx_pump_interval_ms)
        self._rx_pump_timer.timeout.connect(self._pump_rx)

        self._link_timer = QTimer(self)
        self._link_timer.setInterval(self._cfg.link_timeout_ms)
        self._link_timer.timeout.connect(self._check_link)

        # single-shot timer to grey-out CAN1 badge after 500ms of no RX
        self._can_alive_timer = QTimer(self)
        self._can_alive_timer.setSingleShot(True)
        self._can_alive_timer.timeout.connect(
            lambda: self.bdg_can.setLevel(InfoLevel.INFOAMTION))

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(self._cfg.ui_refresh_interval_ms)
        self._ui_timer.timeout.connect(self._refresh_ui)
        self._ui_timer.start()  # always refresh; safe when disconnected

        # chart push: 150ms tick (matches SpeedChart._PUSH_MS)
        self._chart_timer = QTimer(self)
        self._chart_timer.setInterval(150)
        self._chart_timer.timeout.connect(self._push_chart)

    def _start_timers(self):
        self._heartbeat_timer.start()
        self._query_timer.start()
        self._rx_pump_timer.start()
        self._link_timer.start()
        self._chart_timer.start()

    def _stop_timers(self):
        for t in (self._heartbeat_timer, self._query_timer,
                  self._rx_pump_timer, self._link_timer,
                  self._can_alive_timer, self._chart_timer):
            t.stop()

    def _teardown_can(self, reason: str):
        # safety: send two zeros if we were running
        if self._state.running and self._can.isCanOpen:
            self._state.running = False
            self._state.set_rpm = 0
            try:
                self._protocol.send_speed_setpoint(0)
                QApplication.processEvents()
                self._protocol.send_speed_setpoint(0)
            except Exception:
                pass
        self._stop_timers()
        if self._can.isCanOpen:
            self._can.close_device()
        self.btn_can.setChecked(False)
        self.btn_can.setText("打开 CAN")
        self._state.has_received = False
        self._set_disconnected_state()
        if reason:
            InfoBar.warning(
                title="CAN 已断开",
                content=reason,
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=4000,
                parent=self,
            )

    def _on_heartbeat(self):
        rpm = self._state.set_rpm if self._state.running else 0
        self._protocol.send_speed_setpoint(rpm)

    def _on_query(self):
        self._protocol.send_query0()
        self._protocol.send_query1()

    def _pump_rx(self):
        if not self._can.isCanOpen:
            return
        msgs, ret = self._can.read_ch(self._cfg.can_channel)
        if ret < 0:
            self._teardown_can(reason="CAN 读取失败，已自动断开")
            return
        if ret > 0:
            self.bdg_can.setLevel(InfoLevel.SUCCESS)
            self._can_alive_timer.start(500)
        for m in msgs:
            self._protocol.on_rx(m)

    def _check_link(self):
        s = self._state
        if not s.has_received:
            self.bdg_link.setLevel(InfoLevel.INFOAMTION)
            return
        last = max(s.last_rx_status0_ts, s.last_rx_status1_ts)
        if (time.time() - last) * 1000 > self._cfg.link_timeout_ms:
            self.bdg_link.setLevel(InfoLevel.INFOAMTION)
        else:
            self.bdg_link.setLevel(InfoLevel.SUCCESS)

    def _push_chart(self):
        if not self._can.isCanOpen:
            return
        self.chart.push(self._state.actual_rpm, self._state.set_rpm)

    def _refresh_ui(self):
        s = self._state
        if s.has_received:
            self.lbl_actual.setText(str(s.actual_rpm))
            self.m_volt.set_value(f"{s.bus_voltage}")
            self.m_curr.set_value(f"{s.bus_current}")
            self.m_phase.set_value(f"{s.phase_current_a} / {s.phase_current_b}")
            self.m_temp.set_value(f"{s.motor_temp_1} / {s.motor_temp_2}")
        else:
            self.lbl_actual.setText("0")
            for m in (self.m_volt, self.m_curr, self.m_phase, self.m_temp):
                m.set_value("— —")
        self.lbl_setpoint.setText(f"当前生效: {s.set_rpm} r/min")
        self.lbl_run_state.setText("状态: 运行中" if s.running else "状态: 停机")
        self._refresh_faults()

    def _refresh_faults(self):
        active = set()
        active_labels = []
        for badge_key, badge in self._fault_badges.items():
            on = self._state.flags.get(badge_key, False)
            if on:
                active.add(badge_key)
                badge.setLevel(InfoLevel.ERROR)
            else:
                badge.setLevel(InfoLevel.INFOAMTION)
        # find newly-raised faults
        newly = active - self._prev_active_keys
        if newly:
            label_map = {k: lbl for tab in (
                STATUS0_FLAGS1_BITS, STATUS0_FLAGS4_BITS,
                STATUS1_FLAGS1_BITS, STATUS1_FLAGS2_BITS) for k, lbl in tab if lbl}
            content = "激活: " + ", ".join(label_map[k] for k in newly if k in label_map)
            InfoBar.error(
                title="故障",
                content=content,
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=3000,
                parent=self,
            )
        self._prev_active_keys = active

    def closeEvent(self, event):
        self._teardown_can(reason=None)
        super().closeEvent(event)
```

- [ ] **Step 2: 静态导入**

```bash
python -c "import motor_widget; print('OK')"
```

Expected: `OK`.

- [ ] **Step 3: 提交**

```bash
git add motor_widget.py
git commit -m "feat(ui): wire timers, RX pump, chart push, fault InfoBar in MotorWidget

Timers: heartbeat (300ms), query (100ms), rx_pump (30ms), link (500ms),
ui_refresh (200ms), chart push (150ms). closeEvent always sends two
zero-speed frames before closing the device.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 14: 重写 main.py 为单页壳

**Files:**
- Modify (rewrite): `main.py`

- [ ] **Step 1: 重写 main.py**

```python
# main.py
"""Entry point for the 250kW motor controller HMI."""
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QMainWindow
from qfluentwidgets import setThemeColor

from config_manager import ConfigManager
from HDL_CAN import CANDev
from motor_widget import MotorWidget


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._cfg = ConfigManager().load()
        self._can = CANDev(
            baud_rate=self._cfg.can_baud_rate,
            channel=self._cfg.can_channel,
        )
        setThemeColor("#28afe9")

        self._widget = MotorWidget(can_device=self._can, config=self._cfg, parent=self)
        self.setCentralWidget(self._widget)
        self.setWindowTitle(self._cfg.device_name)
        self.setWindowIcon(QIcon("./img/star.png"))
        self.resize(1200, 800)
        self.setMinimumSize(1024, 720)

    def closeEvent(self, event):
        # MotorWidget.closeEvent handles safe-stop; just close device on quit.
        try:
            self._widget.close()
        finally:
            if self._can.isCanOpen:
                self._can.close_device()
        event.accept()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 静态导入**

```bash
python -c "import main; print('OK')"
```

Expected: `OK`.

- [ ] **Step 3: 提交**

```bash
git add main.py
git commit -m "refactor(main): collapse to single-page motor HMI shell

Drops navigation, tray, theme switch, profile menu, manual page.
QMainWindow with MotorWidget as central; CANDev params from config.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 15: 重写 build.py / build.bat / start.bat（全英文）

**Files:**
- Modify (rewrite): `build.bat`, `build.py`, `start.bat`

- [ ] **Step 1: 重写 build.bat**

```bat
@echo off
setlocal
chcp 65001 >nul
python build.py %*
endlocal
```

- [ ] **Step 2: 重写 build.py**

```python
# build.py
"""Build the MotorController.exe via PyInstaller. English-only logs."""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def _clean():
    for d in ("build", "dist"):
        path = os.path.join(ROOT, d)
        if os.path.isdir(path):
            print(f"[build] cleaning {path}")
            shutil.rmtree(path, ignore_errors=True)


def _add_data(src, dst):
    src_abs = os.path.join(ROOT, src)
    if os.path.exists(src_abs):
        return ["--add-data", f"{src};{dst}"]
    print(f"[build] skip missing data: {src}")
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", action="store_true",
                     help="keep console window for debugging")
    args = ap.parse_args()

    _clean()

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", "MotorController",
        "--noconfirm",
        "main.py",
    ]
    if not args.debug:
        cmd.append("--windowed")

    if os.path.exists(os.path.join(ROOT, "img", "star.png")):
        cmd.extend(["--icon", "img/star.png"])

    cmd.extend(_add_data("ControlCAN.dll", "."))
    cmd.extend(_add_data("config.json", "."))
    cmd.extend(_add_data("resource", "resource"))
    cmd.extend(_add_data("img", "img"))

    print("[build] running:", " ".join(cmd))
    rc = subprocess.run(cmd, cwd=ROOT).returncode
    if rc != 0:
        print(f"[build] FAILED with exit code {rc}")
        sys.exit(rc)

    exe = os.path.join("dist", "MotorController", "MotorController.exe")
    print(f"[build] OK: {exe}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: 重写 start.bat**

```bat
@echo off
chcp 65001 >nul
python main.py
```

- [ ] **Step 4: 提交**

```bash
git add build.bat build.py start.bat
git commit -m "build: rewrite build scripts with English-only output

Single build.py wrapping PyInstaller; build.bat/start.bat just
chcp 65001 + invoke python. Drops Nuitka/onefile/folder variants.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 16: 更新 requirements / .gitignore / config.json / README / CI

**Files:**
- Modify: `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `config.json`, `README.md`, `.github/workflows/ci.yml`

- [ ] **Step 1: 写 requirements.txt**

```
PyQt5>=5.15
pyqt5-fluent-widgets[full]
```

- [ ] **Step 2: 写 requirements-dev.txt**

```
-r requirements.txt
pytest
pytest-qt
pyinstaller
```

- [ ] **Step 3: 写 .gitignore**

```
__pycache__/
*.pyc
*.pyo
.pytest_cache/
build/
dist/
release/
*.spec
.vscode/
.idea/
*.egg-info/
```

- [ ] **Step 4: 写 config.json（默认）**

```json
{
  "device_name": "250kW Motor Controller",
  "can_baud_rate": 500000,
  "can_channel": 0,
  "speed_max": 3000,
  "speed_min_setpoint": 10,
  "allow_negative_speed": false,
  "heartbeat_interval_ms": 300,
  "query_interval_ms": 100,
  "rx_pump_interval_ms": 30,
  "ui_refresh_interval_ms": 200,
  "link_timeout_ms": 500,
  "chart_window_seconds": 60
}
```

- [ ] **Step 5: 重写 README.md**

```markdown
# 250kW Motor Controller HMI

A single-page desktop GUI for controlling and monitoring a 250kW motor
drive over CAN 2.0B (extended frame, 500 kbps) using a USB-CAN II adapter.

## Features

- Speed display + setting via input + Set button
- Start / Stop with safe stop sequence (two zero-speed frames)
- Bus voltage / current, phase current Ia/Ib, motor temperature T1/T2
- 28 fault bits live grid + InfoBar alerts on rising edge
- Real-time speed chart (actual + setpoint, 60-second window)

## Configuration

`config.json` is auto-created on first launch. See
`docs/superpowers/specs/2026-05-09-motor-controller-rewrite-design.md`
section 5 for field reference.

## Build

```
build.bat            # build dist/MotorController/MotorController.exe
build.bat --debug    # keep console window
```

## Run (development)

```
start.bat
```

## Tests

```
pip install -r requirements-dev.txt
pytest tests/
```

## Manual Test

1. Plug in USB-CAN, launch the executable.
2. Click "打开 CAN" — CAN1 badge turns green.
3. Click Start — speed reading goes from 0 to ~10 r/min; chart shows the solid line.
4. Type 1500, click Set — setpoint dashed line jumps to 1500, actual line follows.
5. Click Stop — actual line returns to 0; CAN sniff should show two adjacent `00 00` frames.
6. Unplug USB-CAN — link badge greys out, InfoBar warns, controls return to disconnected state.
7. Edit `config.json` to set heartbeat_interval_ms to 1000, restart — heartbeat period changes.

## License

MIT.
```

- [ ] **Step 6: 重写 .github/workflows/ci.yml**

```yaml
name: CI
on: [push, pull_request]
jobs:
  test:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install pytest
      - run: pytest tests/test_config_manager.py tests/test_motor_protocol.py -v
```

> 注意：CI 不安装 PyQt5/qfluentwidgets——`config_manager` 和 `motor_protocol` 不依赖它们。`motor_state` 是 protocol 的依赖也不依赖 PyQt。

- [ ] **Step 7: 跑一次 pytest 全量验证**

```bash
pytest tests/ -v
```

Expected: 所有 protocol + config 测试通过，无 PyQt 导入错误。

- [ ] **Step 8: 提交**

```bash
git add requirements.txt requirements-dev.txt .gitignore config.json README.md .github/workflows/ci.yml
git commit -m "chore: refresh requirements, gitignore, config, README, CI for motor HMI

CI runs only protocol + config tests (no PyQt dependency required
on CI runner). README captures features, build, and manual test
checklist.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 17: 可选 — pytest-qt 烟雾测试

**Files:**
- Create: `tests/test_motor_widget_smoke.py`

> 此 task 可跳过；CI 不跑这层。当本地 pytest-qt 装好时手动验证。

- [ ] **Step 1: 写 fake CANDev + 烟雾测试**

```python
# tests/test_motor_widget_smoke.py
import pytest

pytestmark = pytest.mark.skipif(
    pytest.importorskip("pytestqt", reason="pytest-qt not installed") is None,
    reason="pytest-qt required",
)


class FakeCAN:
    def __init__(self):
        self.sent = []
        self.isCanOpen = False

    def open_device(self):
        self.isCanOpen = True
        return True

    def close_device(self):
        self.isCanOpen = False

    def send_data(self, channel, can_id, data):
        self.sent.append((channel, can_id, bytes(data)))

    def read_ch(self, channel):
        return [], 0


def _new_widget(qtbot):
    from config_manager import AppConfig
    from motor_widget import MotorWidget
    can = FakeCAN()
    w = MotorWidget(can_device=can, config=AppConfig())
    qtbot.addWidget(w)
    return w, can


def test_widget_launches(qtbot):
    w, _ = _new_widget(qtbot)
    assert w.isWindow() is False  # embedded
    assert w._state.running is False


def test_set_button_updates_setpoint(qtbot):
    w, _ = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()  # opens fake CAN
    w._on_start_clicked()  # enables Set
    w.spn_set.setValue(1500)
    w._on_set_clicked()
    assert w._state.set_rpm == 1500


def test_stop_resets_setpoint_and_sends_twice(qtbot):
    w, can = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()
    w._on_start_clicked()
    w._state.set_rpm = 1500
    can.sent.clear()
    w._on_stop_clicked()
    assert w._state.set_rpm == 0
    assert w._state.running is False
    # last two sends must be zero-speed
    last_two = [d for _, cid, d in can.sent[-2:]]
    assert last_two == [b"\x00\x00", b"\x00\x00"]


def test_start_uses_min_rpm(qtbot):
    w, _ = _new_widget(qtbot)
    w.btn_can.setChecked(True)
    w._toggle_can()
    w._state.set_rpm = 0
    w._on_start_clicked()
    assert w._state.set_rpm == 10  # default speed_min_setpoint
    assert w.spn_set.value() == 10
```

- [ ] **Step 2: 本地跑（可选）**

```bash
pip install pytest-qt
pytest tests/test_motor_widget_smoke.py -v
```

Expected: 4 passed（若 pytest-qt 未装则 skip）。

- [ ] **Step 3: 提交**

```bash
git add tests/test_motor_widget_smoke.py
git commit -m "test(ui): add optional pytest-qt smoke tests for MotorWidget

Skipped on CI (no PyQt). Verifies Start uses min_rpm, Stop sends
two zero-speed frames, Set updates state.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 18: 全量测试与本地手动 GUI 验证

**Files:**（无修改，仅验证）

- [ ] **Step 1: 跑 CI 等价测试**

```bash
pytest tests/test_config_manager.py tests/test_motor_protocol.py -v
```

Expected: 全绿。

- [ ] **Step 2: 启动 GUI（不连 CAN）**

```bash
python main.py
```

Expected：窗口出现，标题"250kW Motor Controller"；点"打开 CAN"会因为 DLL 找设备失败而 InfoBar 报错（无设备时正常行为）；故障网格全部灰。

- [ ] **Step 3: 关闭窗口，确认无异常 stdout**

- [ ] **Step 4: 不需要 commit**（仅验证）

> 若 Step 2 失败，回到对应 Task 修复并 commit；不要直接修原 commit。

---

## Task 19: Git 仓库重新初始化

**Files:**（git 元数据）

> 不可逆操作；Step 1 是备份。

- [ ] **Step 1: 备份当前 .git 到上级目录**

```bash
cp -R .git ../OledVersionHostComputer.git.backup
```

Expected: 备份目录创建。

- [ ] **Step 2: 删除当前 .git**

```bash
rm -rf .git
```

- [ ] **Step 3: 初始化新仓库**

```bash
git init
git config user.name "$(git -C ../OledVersionHostComputer.git.backup config user.name)"
git config user.email "$(git -C ../OledVersionHostComputer.git.backup config user.email)"
```

- [ ] **Step 4: 添加全部保留文件并首次提交**

```bash
git add .
git status   # 验证：__pycache__, dist/, build/ 都被 .gitignore 排除
git commit -m "init: 250kW motor controller HMI

Single-page PyQt5/qfluentwidgets GUI for controlling a 250kW motor
drive over CAN 2.0B at 500 kbps. Features speed control, voltage/
current/temperature monitoring, 28-bit fault grid, and real-time
speed chart. Configuration via config.json.

Protocol spec: doc/250kW电机驱动器控制通讯协议.md
Design: docs/superpowers/specs/2026-05-09-motor-controller-rewrite-design.md

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

- [ ] **Step 5: 验证 git log 只有一条**

```bash
git log --oneline
```

Expected: 单行输出。

- [ ] **Step 6: 提示备份位置**

> 备份在 `../OledVersionHostComputer.git.backup`。需要时可恢复，新仓库稳定后可手动删除。
