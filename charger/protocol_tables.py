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
