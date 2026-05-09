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
