"""GB/T 27930-2015 protocol constants and field-spec primitives.

PGN values verified against GB/T 27930-2015 §11 message tables (doc/full.md).
All application messages are PDU1 with PF<0xF0; the canonical PGN form is
0x00pf00 — `encode_29bit_id` substitutes the destination address into the
PS byte at runtime.

Source addresses (§7.6 Table 2):
    SECC (charger / supply equipment communication controller) = 86 (0x56)
    EVCC (vehicle / electric-vehicle communication controller) = 244 (0xF4)
"""
from dataclasses import dataclass
from typing import Dict, List


# ---------------------------------------------------------------------------
# Default J1939 source addresses (§7.6 Table 2)
# ---------------------------------------------------------------------------
ADDR_CHARGER_DEFAULT = 0x56          # SECC
ADDR_BMS_DEFAULT     = 0xF4          # EVCC

# ---------------------------------------------------------------------------
# Application PGNs — canonical form 0x00pf00 (PS=0); destination is OR-ed in
# at runtime by encode_29bit_id().  Verified against doc/full.md §11.x tables.
# ---------------------------------------------------------------------------
PGN_CHM = 0x002600          # §11.1.1   charger handshake          PF=0x26
PGN_BHM = 0x002700          # §11.1.2   BMS handshake              PF=0x27
PGN_CRM = 0x000100          # §11.1.3   charger recognition reply  PF=0x01
PGN_BRM = 0x000200          # §11.1.4   BMS recognition (multi)    PF=0x02
PGN_BCP = 0x000600          # §11.2.1   BMS charge parameters      PF=0x06
PGN_CTS = 0x000700          # §11.2.2   charger time sync          PF=0x07
PGN_CML = 0x000800          # §11.2.3   charger max output         PF=0x08
PGN_BRO = 0x000900          # §11.2.4   BMS ready                  PF=0x09
PGN_CRO = 0x000A00          # §11.2.5   charger ready              PF=0x0A
PGN_BCL = 0x001000          # §11.3.1   BMS charge demand          PF=0x10
PGN_BCS = 0x001100          # §11.3.2   BMS charge status (multi)  PF=0x11
PGN_CCS = 0x001200          # §11.3.3   charger charge status      PF=0x12
PGN_BSM = 0x001300          # §11.3.4   BMS battery status info    PF=0x13
PGN_BMV = 0x001500          # §11.3.5   single-cell voltages (multi) PF=0x15
PGN_BMT = 0x001600          # §11.3.6   battery temperatures (multi) PF=0x16
PGN_BSP = 0x001700          # §11.3.7   battery reserved bytes     PF=0x17
PGN_BST = 0x001900          # §11.3.8   BMS stop request           PF=0x19
PGN_CST = 0x001A00          # §11.3.9   charger stop reply         PF=0x1A
PGN_BSD = 0x001C00          # §11.4.1   vehicle charge stats       PF=0x1C
PGN_CSD = 0x001D00          # §11.4.2   charger charge stats       PF=0x1D
PGN_BEM = 0x001E00          # §11.5.1   BMS error report           PF=0x1E
PGN_CEM = 0x001F00          # §11.5.2   charger error report       PF=0x1F

# ---------------------------------------------------------------------------
# J1939 transport protocol PGNs (§7.5)
# ---------------------------------------------------------------------------
PGN_TP_CM = 0x00EC00         # connection management
PGN_TP_DT = 0x00EB00         # data transfer

# TP.CM control bytes (§7.5 / SAE J1939-21).
TP_CM_RTS     = 16    # destination-specific request to send (CMDT initiator)
TP_CM_CTS     = 17    # clear to send (CMDT responder)
TP_CM_EOM_ACK = 19    # end-of-message acknowledgment (CMDT responder)
TP_CM_BAM     = 32    # broadcast announce
TP_CM_ABORT   = 255   # connection abort (either party)

# Per §8.7 unused / undefined bits and bytes are filled with `1`.
PAD = 0xFF


@dataclass(frozen=True)
class FieldSpec:
    """Description of one signal inside a frame payload.

    physical = raw * scale + bias
    raw      = round((physical - bias) / scale), little-endian, unsigned by default.
    """
    name: str
    byte_offset: int
    length: int                # 1..8 bytes
    scale: float = 1.0
    bias: float = 0.0
    unit: str = ""
    signed: bool = False


def pack_fields(spec: List[FieldSpec], payload_len: int, **values) -> bytes:
    """Encode a dict of field values into a fixed-length byte payload.

    Unfilled bytes are padded with PAD (0xFF) per §8.7.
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
# Per-frame total payload length (§11.x). >8 byte frames travel via TP.BAM.
# ---------------------------------------------------------------------------

FRAME_LENGTHS: Dict[str, int] = {
    # charger → BMS
    "CHM": 3,        # §11.1.1
    "CRM": 8,        # §11.1.3
    "CTS": 7,        # §11.2.2 (BCD-encoded)
    "CML": 8,        # §11.2.3
    "CRO": 1,        # §11.2.5
    "CCS": 7,        # §11.3.3
    "CST": 4,        # §11.3.9

    # BMS → charger
    "BHM": 2,        # §11.1.2
    "BRM": 49,       # §11.1.4 (multi-frame)
    "BCP": 13,       # §11.2.1 (multi-frame)
    "BRO": 1,        # §11.2.4
    "BCL": 5,        # §11.3.1
    "BCS": 9,        # §11.3.2 (multi-frame; 9 > 8 ⇒ TP.BAM)
    "BSM": 7,        # §11.3.4
    "BMV": 2,        # §11.3.5 minimum (variable up to 512; multi-frame)
    "BMT": 1,        # §11.3.6 minimum (variable up to 128; multi-frame)
    "BSP": 16,       # §11.3.7 (multi-frame)
    "BST": 4,        # §11.3.8
    "BSD": 7,        # §11.4.1
    "BEM": 4,        # §11.5.1

    # charger → BMS (additional)
    "CSD": 8,        # §11.4.2
    "CEM": 4,        # §11.5.2
}


# ---------------------------------------------------------------------------
# Per-frame field layouts.
# Multi-byte signals are little-endian unsigned unless `signed=True`.
# Frames with non-trivial encoding (BCD, packed bit-fields, byte-array blobs)
# use empty `FRAME_SPECS` and override `to_bytes`/`from_bytes` on the class.
# ---------------------------------------------------------------------------

FRAME_SPECS: Dict[str, List[FieldSpec]] = {
    # ---- charger → BMS -----------------------------------------------------
    "CHM": [
        # §11.1.1: 3 protocol-version bytes locked to {0x01, 0x01, 0x00}.
        FieldSpec("version_lo",  0, 1),
        FieldSpec("version_mid", 1, 1),
        FieldSpec("version_hi",  2, 1),
    ],
    "CRM": [
        # §11.1.3: SPN2560 recognition byte + SPN2561 charger ID + SPN2562 region.
        FieldSpec("recognition",   0, 1),     # 0xAA = recognised, 0x00 = not
        FieldSpec("charger_sn_lo", 1, 4),     # opaque 4-byte charger ID
        FieldSpec("region_code",   5, 3),     # 3-byte ASCII region (optional)
    ],
    "CTS": [],   # §11.2.2 BCD encoding handled in CTS class
    "CML": [
        # §11.2.3: 4 × uint16 voltage/current limits.
        FieldSpec("max_voltage_v", 0, 2, scale=0.1,                unit="V"),
        FieldSpec("min_voltage_v", 2, 2, scale=0.1,                unit="V"),
        FieldSpec("max_current_a", 4, 2, scale=0.1, bias=-400.0,   unit="A"),
        FieldSpec("min_current_a", 6, 2, scale=0.1, bias=-400.0,   unit="A"),
    ],
    "CRO": [
        FieldSpec("ready", 0, 1),             # 0xAA = ready, 0x00 = not
    ],
    "CCS": [
        # §11.3.3: actual V/A, charge time, then SPN3929 charge-allow bits.
        FieldSpec("voltage_v",         0, 2, scale=0.1,                unit="V"),
        FieldSpec("current_a",         2, 2, scale=0.1, bias=-400.0,   unit="A"),
        FieldSpec("charge_time_min",   4, 2,                            unit="min"),
        FieldSpec("charge_allow_bits", 6, 1),  # bits 0-1 = allow/pause; 6 unused = 1
    ],
    "CST": [
        # §11.3.9: 1+2+1 byte bitmap.
        FieldSpec("reason_bits", 0, 1),
        FieldSpec("fault_bits",  1, 2),
        FieldSpec("error_bits",  3, 1),
    ],

    # ---- BMS → charger -----------------------------------------------------
    "BHM": [
        FieldSpec("max_battery_voltage_v", 0, 2, scale=0.1, unit="V"),
    ],
    "BRM": [],   # §11.1.4 byte-array blob handled in BRM class
    "BCP": [
        # §11.2.1: order matters — single 13-byte payload (multi-frame).
        FieldSpec("max_cell_voltage_v",        0, 2, scale=0.01,               unit="V"),
        FieldSpec("max_charge_current_a",      2, 2, scale=0.1, bias=-400.0,   unit="A"),
        FieldSpec("max_energy_kwh",            4, 2, scale=0.1,                unit="kWh"),
        FieldSpec("max_total_voltage_v",       6, 2, scale=0.1,                unit="V"),
        FieldSpec("max_temperature_c",         8, 1, bias=-50.0,               unit="C"),
        FieldSpec("soc",                       9, 2, scale=0.1,                unit="%"),
        FieldSpec("current_battery_voltage_v",11, 2, scale=0.1,                unit="V"),
    ],
    "BRO": [
        FieldSpec("ready", 0, 1),             # 0xAA = ready, 0x00 = not
    ],
    "BCL": [
        # §11.3.1: 5 bytes — voltage demand, current demand, mode.
        FieldSpec("voltage_demand_v", 0, 2, scale=0.1,              unit="V"),
        FieldSpec("current_demand_a", 2, 2, scale=0.1, bias=-400.0, unit="A"),
        FieldSpec("charge_mode",      4, 1),  # 0x01=CV, 0x02=CC
    ],
    "BCS": [],   # §11.3.2 SPN3077 packed cell voltage handled in BCS class
    "BSM": [
        # §11.3.4: cell V/temp markers + 2 status bytes (4×2-bit each).
        FieldSpec("max_cell_voltage_no",  0, 1),                    # SPN3085 1..256
        FieldSpec("max_cell_temp_c",      1, 1, bias=-50.0,  unit="C"),
        FieldSpec("max_temp_probe_no",    2, 1),
        FieldSpec("min_cell_temp_c",      3, 1, bias=-50.0,  unit="C"),
        FieldSpec("min_temp_probe_no",    4, 1),
        FieldSpec("status_bits_1",        5, 1),                    # SPN3090..3093
        FieldSpec("status_bits_2",        6, 1),                    # SPN3094..3096
    ],
    "BMV": [],   # §11.3.5 variable-length packed cell array, custom class
    "BMT": [],   # §11.3.6 variable-length temperature array, custom class
    "BSP": [],   # §11.3.7 reserved bytes, custom class
    "BST": [
        # §11.3.8: 1+2+1 byte bitmap.
        FieldSpec("reason_bits", 0, 1),
        FieldSpec("fault_bits",  1, 2),
        FieldSpec("error_bits",  3, 1),
    ],
    "BSD": [
        # §11.4.1: charge-end statistics from the vehicle.
        FieldSpec("stop_soc",            0, 1, unit="%"),
        FieldSpec("min_cell_voltage_v",  1, 2, scale=0.01,            unit="V"),
        FieldSpec("max_cell_voltage_v",  3, 2, scale=0.01,            unit="V"),
        FieldSpec("min_temp_c",          5, 1,            bias=-50.0, unit="C"),
        FieldSpec("max_temp_c",          6, 1,            bias=-50.0, unit="C"),
    ],
    "CSD": [
        # §11.4.2: charge-end statistics from the charger.
        FieldSpec("charge_time_min",     0, 2,                        unit="min"),
        FieldSpec("output_energy_kwh",   2, 2, scale=0.1,             unit="kWh"),
        FieldSpec("charger_sn",          4, 4),                       # opaque ID
    ],
    "BEM": [
        # §11.5.1: 4 × 1-byte bitmaps, each holding 2..4 × 2-bit timeout flags.
        FieldSpec("crm_timeout_bits",    0, 1),  # SPN3901+3902
        FieldSpec("cml_cro_bits",        1, 1),  # SPN3903+3904
        FieldSpec("ccs_cst_bits",        2, 1),  # SPN3905+3906
        FieldSpec("csd_reserved_bits",   3, 1),  # SPN3907 + reserved
    ],
    "CEM": [
        # §11.5.2: 4 × 1-byte bitmaps, charger-side timeout flags.
        FieldSpec("brm_bits",            0, 1),  # SPN3921 (only)
        FieldSpec("bcp_bro_bits",        1, 1),  # SPN3922+3923
        FieldSpec("bcs_bcl_bst_bits",    2, 1),  # SPN3924+3925+3926
        FieldSpec("bsd_bsm_bits",        3, 1),  # SPN3927+3928
    ],
}
