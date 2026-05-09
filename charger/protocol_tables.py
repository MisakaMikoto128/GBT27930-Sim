"""GB/T 27930-2015 protocol constants and field-spec primitives.

PGN values below were taken from the project design doc and MUST be
verified against GB/T 27930-2015 Appendix A before relying on them.
Mark verified entries with a trailing `# verified` comment.

VERIFICATION GATE
-----------------
Every PGN constant in this file was sourced from the project design doc.
Before Task 4 is started, a human must open the GB/T 27930-2015 standard
PDF (Appendix A, Table of message identifiers) and confirm each value.
Verified constants should be annotated with `# verified` inline.
If a value differs from the standard, fix the constant here and re-run
`pytest tests/test_protocol_tables.py -v` before proceeding.
"""
from dataclasses import dataclass
from typing import Dict, List


# Default J1939 source addresses
ADDR_CHARGER_DEFAULT = 0x56
ADDR_BMS_DEFAULT     = 0xF4

# Single-frame PGNs (8-byte payload)
PGN_CHM = 0x00AA56
PGN_CRM = 0x00AA57
PGN_BHM = 0x00AA58
PGN_CTS = 0x001E01
PGN_CML = 0x001E02
PGN_CRO = 0x001E07
PGN_BRO = 0x001E08
PGN_BCL = 0x001E11
PGN_CCS = 0x001E12
PGN_BCS = 0x001E13
PGN_BST = 0x001E14
PGN_CST = 0x001E15

# Multi-frame PGNs (carried via TP.BAM)
PGN_BRM = 0x00AAF9
PGN_BCP = 0x001E00

# J1939 transport-protocol PGNs
PGN_TP_CM = 0x00EC00      # connection management
PGN_TP_DT = 0x00EB00      # data transfer

# TP control-byte values (BAM uses 32; CMDT not implemented here)
TP_CM_BAM = 32

# Fill byte for unused trailing bytes in 8-byte frames
PAD = 0xFF


@dataclass(frozen=True)
class FieldSpec:
    """Description of one signal inside a frame payload.

    physical = raw * scale + bias
    raw      = round((physical - bias) / scale), little-endian, unsigned by default.
    """
    name: str
    byte_offset: int
    length: int                # 1, 2, or 4 bytes
    scale: float = 1.0
    bias: float = 0.0
    unit: str = ""
    signed: bool = False


def pack_fields(spec: List[FieldSpec], payload_len: int, **values) -> bytes:
    """Encode a dict of field values into a fixed-length byte payload.

    Unfilled bytes are padded with PAD (0xFF) per J1939 convention.
    """
    buf = bytearray([PAD] * payload_len)
    for f in spec:
        if f.name not in values:
            raise KeyError(f"missing value for field '{f.name}'")
        if f.byte_offset + f.length > payload_len:
            raise ValueError(
                f"field '{f.name}' [offset={f.byte_offset}, length={f.length}] "
                f"exceeds payload_len={payload_len}")
        physical = float(values[f.name])
        raw = int(round((physical - f.bias) / f.scale))
        if f.signed:
            lo, hi = -(1 << (f.length * 8 - 1)), (1 << (f.length * 8 - 1)) - 1
        else:
            lo, hi = 0, (1 << (f.length * 8)) - 1
        if raw < lo or raw > hi:
            raise ValueError(
                f"field '{f.name}' raw={raw} out of {f.length}-byte range")
        buf[f.byte_offset:f.byte_offset + f.length] = raw.to_bytes(
            f.length, "little", signed=f.signed)
    return bytes(buf)


def unpack_fields(spec: List[FieldSpec], data: bytes) -> Dict[str, float]:
    """Decode a payload back to a dict of physical values."""
    out: Dict[str, float] = {}
    for f in spec:
        chunk = data[f.byte_offset:f.byte_offset + f.length]
        if len(chunk) < f.length:
            raise ValueError(
                f"field '{f.name}' needs {f.length} bytes; have {len(chunk)}")
        raw = int.from_bytes(chunk, "little", signed=f.signed)
        out[f.name] = raw * f.scale + f.bias
    return out


# ---------------------------------------------------------------------------
# Per-frame field layouts.
# Resolution / offset / unit columns mirror GB/T 27930-2015 Appendix A.
# All multi-byte signals are little-endian unsigned unless `signed=True`.
# ---------------------------------------------------------------------------

# VERIFICATION GATE: All 14 byte layouts below are best-effort first-cuts
# based on the GB/T 27930-2015 design summary. Before merging this task,
# open the standard, walk each FRAME_SPECS entry byte-by-byte, and fix any
# mismatch. Mark each verified frame with a comment `# layout verified yyyy-mm-dd`
# so the next engineer can tell.

FRAME_LENGTHS: Dict[str, int] = {
    "CHM": 8,
    "CRM": 8,
    "BHM": 8,
    "BRM": 17,    # multi-frame
    "CTS": 8,
    "CML": 8,
    "CRO": 8,
    "BRO": 8,
    "BCP": 13,    # multi-frame
    "BCL": 8,
    "CCS": 8,
    "BCS": 8,
    "BST": 8,
    "CST": 8,
}

FRAME_SPECS: Dict[str, List[FieldSpec]] = {
    # ----- 桩→车 -----------------------------------------------------------
    "CHM": [
        # Byte 0..1: 充电机协议版本号（保留 0xAAAAAA 之类常量；按标准填）
        FieldSpec("version_lo", 0, 1),
        FieldSpec("version_mid", 1, 1),
        FieldSpec("version_hi", 2, 1),
    ],
    "CRM": [
        FieldSpec("recognition", 0, 1),                     # 0xAA=辨识成功 0x00=未辨识
        FieldSpec("charger_sn_lo", 1, 4),                   # placeholder; see standard
        FieldSpec("region_code_b0", 5, 1),                  # split from 3-byte region code
        FieldSpec("region_code_b1", 6, 1),
        FieldSpec("region_code_b2", 7, 1),
    ],
    "CTS": [
        FieldSpec("year",   0, 2),
        FieldSpec("month",  2, 1),
        FieldSpec("day",    3, 1),
        FieldSpec("hour",   4, 1),
        FieldSpec("minute", 5, 1),
        FieldSpec("second", 6, 1),
    ],
    "CML": [
        FieldSpec("max_voltage_v", 0, 2, scale=0.1, unit="V"),
        FieldSpec("min_voltage_v", 2, 2, scale=0.1, unit="V"),
        FieldSpec("max_current_a", 4, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("min_current_a", 6, 2, scale=0.1, bias=-400.0, unit="A"),
    ],
    "CRO": [
        FieldSpec("ready", 0, 1),                           # 0xAA=就绪 0x00=未就绪
    ],
    "CCS": [
        FieldSpec("voltage_v",        0, 2, scale=0.1, unit="V"),
        FieldSpec("current_a",        2, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("charge_time_min",  4, 2, unit="min"),
        FieldSpec("remaining_time_min", 6, 2, unit="min"),
    ],
    "CST": [
        FieldSpec("reason_bits",   0, 2),       # bitmap, see standard
        FieldSpec("fault_bits",    2, 4),
        FieldSpec("error_bits",    6, 2),
    ],

    # ----- 车→桩 -----------------------------------------------------------
    "BHM": [
        FieldSpec("max_battery_voltage_v", 0, 2, scale=0.1, unit="V"),
    ],
    "BRM": [
        FieldSpec("version_lo", 0, 1),
        FieldSpec("version_mid", 1, 1),
        FieldSpec("version_hi", 2, 1),
        FieldSpec("battery_type", 3, 1),                # enum
        FieldSpec("capacity_ah",  4, 2, scale=0.1, unit="Ah"),
        FieldSpec("nominal_total_voltage_v", 6, 2, scale=0.1, unit="V"),
        FieldSpec("vin_b0", 8, 1),
        FieldSpec("vin_b1", 9, 1),
        FieldSpec("vin_b2", 10, 1),
        FieldSpec("vin_b3", 11, 1),
        FieldSpec("vin_b4", 12, 1),
        FieldSpec("vin_b5", 13, 1),
        FieldSpec("vin_b6", 14, 1),
        FieldSpec("vin_b7", 15, 1),
        FieldSpec("software_version", 16, 1),
    ],
    "BCP": [
        FieldSpec("max_cell_voltage_v",     0, 2, scale=0.01, unit="V"),
        FieldSpec("max_total_voltage_v",    2, 2, scale=0.1,  unit="V"),
        FieldSpec("max_temperature_c",      4, 1, bias=-50.0, unit="C"),
        FieldSpec("max_charge_current_a",   5, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("max_energy_kwh",         7, 2, scale=0.1, unit="kWh"),
        FieldSpec("nominal_total_voltage_v", 9, 2, scale=0.1, unit="V"),
        FieldSpec("soc",                    11, 1, unit="%"),
        FieldSpec("current_battery_voltage_v", 12, 1, scale=2.0, unit="V"),
        # NOTE: byte 12 layout is the most likely spot to differ from the
        # standard. VERIFY current_battery_voltage_v scale/length carefully.
    ],
    "BRO": [
        FieldSpec("ready", 0, 1),                       # 0xAA=就绪 0x00=未就绪
    ],
    "BCL": [
        FieldSpec("voltage_demand_v",  0, 2, scale=0.1, unit="V"),
        FieldSpec("current_demand_a",  2, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("charge_mode",       4, 1),                       # 1=恒压 2=恒流
        FieldSpec("bms_voltage_v",     5, 2, scale=0.1, unit="V"),
        FieldSpec("soc",               7, 1, unit="%"),
    ],
    "BCS": [
        FieldSpec("voltage_v",         0, 2, scale=0.1, unit="V"),
        FieldSpec("current_a",         2, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("max_cell_voltage_v",4, 2, scale=0.01, unit="V"),
        FieldSpec("soc",               6, 1, unit="%"),
        FieldSpec("remaining_time_min",7, 1, unit="min"),
    ],
    "BST": [
        FieldSpec("reason_bits", 0, 1),
        FieldSpec("fault_bits",  1, 4),
        FieldSpec("error_bits",  5, 1),
    ],
}
