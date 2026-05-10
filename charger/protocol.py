"""Frame dataclasses for GB/T 27930-2015 messages.

Every concrete frame class:
  - has class attrs `name`, `pgn`, `payload_len`, `spec`
  - exposes `to_bytes() -> bytes` and `from_bytes(data) -> Self`
The registry `FRAME_CLASSES` maps name -> class for generic dispatch.

Frames with non-trivial encoding (CTS uses BCD; BCS packs SPN3077 as
12-bit voltage + 4-bit pack number; BRM is mostly opaque byte arrays)
override `to_bytes` / `from_bytes` directly — for those classes the
shared FieldSpec table is left empty.

NOTE: do NOT add `from __future__ import annotations` to this file.
With that import, `dataclasses.fields(cls)[i].type` returns a string
such as `'int'` rather than the actual type object `int`, which would
break the `df.type is int` cast in `from_bytes`. All type annotations
here are simple `int` / `float` / `bytes` — no forward references.
"""

from dataclasses import dataclass, fields as dc_fields
from typing import ClassVar, Dict, List, Type

from charger.protocol_tables import (
    FieldSpec, FRAME_SPECS, FRAME_LENGTHS,
    PGN_CHM, PGN_CRM, PGN_BHM, PGN_BRM,
    PGN_CTS, PGN_CML, PGN_CRO, PGN_BRO, PGN_BCP,
    PGN_BCL, PGN_CCS, PGN_BCS, PGN_BSM, PGN_BMV,
    PGN_BMT, PGN_BSP, PGN_BST, PGN_CST,
    PGN_BSD, PGN_CSD, PGN_BEM, PGN_CEM,
    pack_fields, unpack_fields,
)


class Frame:
    """Common interface; concrete subclasses set class attrs and fields."""
    name: ClassVar[str] = ""
    pgn: ClassVar[int] = 0
    payload_len: ClassVar[int] = 0
    spec: ClassVar[List[FieldSpec]] = []

    def to_bytes(self) -> bytes:
        values = {f.name: getattr(self, f.name) for f in self.spec}
        return pack_fields(self.spec, self.payload_len, **values)

    @classmethod
    def from_bytes(cls, data: bytes):
        values = unpack_fields(cls.spec, data)
        kwargs = {}
        for df in dc_fields(cls):
            v = values[df.name]
            kwargs[df.name] = int(v) if df.type is int else v
        return cls(**kwargs)


def _frame_class(name: str, pgn: int, fields_list: list) -> Type[Frame]:
    """Build a dataclass that mirrors the FRAME_SPECS layout for `name`."""
    spec = FRAME_SPECS[name]
    payload_len = FRAME_LENGTHS[name]
    spec_names = [f.name for f in spec]
    field_names = [n for n, _ in fields_list]
    assert spec_names == field_names, (
        f"{name}: dataclass fields {field_names} do not match spec {spec_names}")

    cls = dataclass(type(name, (Frame,), {
        "__annotations__": {n: t for n, t in fields_list},
        "name": name,
        "pgn": pgn,
        "payload_len": payload_len,
        "spec": spec,
    }))
    return cls


# ---- Simple frames built from FRAME_SPECS -----------------------------------

CHM = _frame_class("CHM", PGN_CHM, [
    ("version_lo", int), ("version_mid", int), ("version_hi", int),
])

CRM = _frame_class("CRM", PGN_CRM, [
    ("recognition", int), ("charger_sn_lo", int), ("region_code", int),
])

BHM = _frame_class("BHM", PGN_BHM, [
    ("max_battery_voltage_v", float),
])

CML = _frame_class("CML", PGN_CML, [
    ("max_voltage_v", float), ("min_voltage_v", float),
    ("max_current_a", float), ("min_current_a", float),
])

CRO = _frame_class("CRO", PGN_CRO, [("ready", int)])
BRO = _frame_class("BRO", PGN_BRO, [("ready", int)])

BCP = _frame_class("BCP", PGN_BCP, [
    ("max_cell_voltage_v", float),
    ("max_charge_current_a", float),
    ("max_energy_kwh", float),
    ("max_total_voltage_v", float),
    ("max_temperature_c", float),
    ("soc", float),                            # §11.2.1 SOC is 2 B @ 0.1 %
    ("current_battery_voltage_v", float),
])

BCL = _frame_class("BCL", PGN_BCL, [
    ("voltage_demand_v", float), ("current_demand_a", float),
    ("charge_mode", int),
])

CCS = _frame_class("CCS", PGN_CCS, [
    ("voltage_v", float), ("current_a", float),
    ("charge_time_min", int), ("charge_allow_bits", int),
])

BST = _frame_class("BST", PGN_BST, [
    ("reason_bits", int), ("fault_bits", int), ("error_bits", int),
])

CST = _frame_class("CST", PGN_CST, [
    ("reason_bits", int), ("fault_bits", int), ("error_bits", int),
])

BSM = _frame_class("BSM", PGN_BSM, [
    ("max_cell_voltage_no", int), ("max_cell_temp_c", float),
    ("max_temp_probe_no", int),   ("min_cell_temp_c", float),
    ("min_temp_probe_no", int),
    ("status_bits_1", int), ("status_bits_2", int),
])

BSD = _frame_class("BSD", PGN_BSD, [
    ("stop_soc", int),
    ("min_cell_voltage_v", float), ("max_cell_voltage_v", float),
    ("min_temp_c", float), ("max_temp_c", float),
])

CSD = _frame_class("CSD", PGN_CSD, [
    ("charge_time_min", int), ("output_energy_kwh", float),
    ("charger_sn", int),
])

BEM = _frame_class("BEM", PGN_BEM, [
    ("crm_timeout_bits", int), ("cml_cro_bits", int),
    ("ccs_cst_bits", int), ("csd_reserved_bits", int),
])

CEM = _frame_class("CEM", PGN_CEM, [
    ("brm_bits", int), ("bcp_bro_bits", int),
    ("bcs_bcl_bst_bits", int), ("bsd_bsm_bits", int),
])


# ---- Frames with custom encoding --------------------------------------------

def _bcd(n: int) -> int:
    """Encode an integer 0..99 as a packed BCD byte."""
    return ((n // 10) << 4) | (n % 10)


def _unbcd(b: int) -> int:
    """Decode a packed BCD byte to its integer value."""
    return ((b >> 4) * 10) + (b & 0x0F)


@dataclass
class CTS(Frame):
    """§11.2.2 charger time-sync — 7 bytes, BCD encoded.

    Per spec table 13 example "2019-10-11 15:20:13" maps to
    byte1=13H second, byte2=20H minute, byte3=15H hour, byte4=11H day,
    byte5=10H month, byte6=20H year-HIGH (century), byte7=19H year-LOW.
    NOTE: year is HIGH-half first then LOW-half on the wire — this is
    backwards from naive intuition but is what the spec mandates.
    """
    second: int = 0
    minute: int = 0
    hour: int = 0
    day: int = 1
    month: int = 1
    year: int = 2026
    name: ClassVar[str] = "CTS"
    pgn: ClassVar[int] = PGN_CTS
    payload_len: ClassVar[int] = 7
    spec: ClassVar[List[FieldSpec]] = []

    def to_bytes(self) -> bytes:
        return bytes([
            _bcd(self.second), _bcd(self.minute), _bcd(self.hour),
            _bcd(self.day),    _bcd(self.month),
            _bcd(self.year // 100),    # CC (high half) — comes first per §11.2.2
            _bcd(self.year % 100),     # YY (low half)  — comes second
        ])

    @classmethod
    def from_bytes(cls, data: bytes) -> "CTS":
        if len(data) < cls.payload_len:
            raise ValueError(f"CTS needs {cls.payload_len} bytes; have {len(data)}")
        return cls(
            second=_unbcd(data[0]),
            minute=_unbcd(data[1]),
            hour=_unbcd(data[2]),
            day=_unbcd(data[3]),
            month=_unbcd(data[4]),
            year=100 * _unbcd(data[5]) + _unbcd(data[6]),
        )


@dataclass
class BCS(Frame):
    """§11.3.2 BMS charge status — 9 bytes (multi-frame, requires TP.BAM).

    Bytes 4..5 (SPN3077) pack the maximum-cell-voltage reading:
      bits  0..11 = max cell voltage @ 0.01 V resolution
      bits 12..15 = pack/group number of that cell (0..15)
    Per §8.7 unused bits are 1 ⇒ default group is 0xF.
    """
    voltage_v: float = 0.0
    current_a: float = 0.0
    max_cell_voltage_v: float = 0.0
    max_cell_pack_no: int = 0xF
    soc: int = 0
    remaining_time_min: int = 0
    name: ClassVar[str] = "BCS"
    pgn: ClassVar[int] = PGN_BCS
    payload_len: ClassVar[int] = 9
    spec: ClassVar[List[FieldSpec]] = []

    def to_bytes(self) -> bytes:
        v_raw = int(round(self.voltage_v / 0.1))
        i_raw = int(round((self.current_a + 400.0) / 0.1))
        cell_raw = int(round(self.max_cell_voltage_v / 0.01)) & 0xFFF
        packed = ((self.max_cell_pack_no & 0xF) << 12) | cell_raw
        return (
            v_raw.to_bytes(2, "little") +
            i_raw.to_bytes(2, "little") +
            packed.to_bytes(2, "little") +
            bytes([self.soc & 0xFF]) +
            self.remaining_time_min.to_bytes(2, "little")
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "BCS":
        if len(data) < cls.payload_len:
            raise ValueError(f"BCS needs {cls.payload_len} bytes; have {len(data)}")
        packed = int.from_bytes(data[4:6], "little")
        return cls(
            voltage_v=int.from_bytes(data[0:2], "little") * 0.1,
            current_a=int.from_bytes(data[2:4], "little") * 0.1 - 400.0,
            max_cell_voltage_v=(packed & 0xFFF) * 0.01,
            max_cell_pack_no=(packed >> 12) & 0xF,
            soc=data[6],
            remaining_time_min=int.from_bytes(data[7:9], "little"),
        )


@dataclass
class BRM(Frame):
    """§11.1.4 BMS recognition — 49 bytes (multi-frame).

    Most fields after byte 7 are optional; per §8.7 absent fields are 0xFF.
    Byte arrays (manufacturer / serial / EVIN / software_version) are exposed
    as fixed-length `bytes` so the caller can stuff ASCII or 0xFF padding.
    """
    version_lo: int = 1
    version_mid: int = 1
    version_hi: int = 0
    battery_type: int = 0xFF
    capacity_ah: float = 0.0
    nominal_total_voltage_v: float = 0.0
    manufacturer: bytes = b"\xFF" * 4
    battery_pack_sn: bytes = b"\xFF" * 4
    prod_year: int = 0xFF                              # SPN2571, bias = year 1985
    prod_month: int = 0xFF
    prod_day: int = 0xFF
    charge_count: bytes = b"\xFF" * 3
    ownership_flag: int = 0xFF
    reserved: int = 0xFF
    evin: bytes = b"\xFF" * 17                         # SPN2575
    software_version: bytes = b"\xFF" * 8              # SPN2576
    name: ClassVar[str] = "BRM"
    pgn: ClassVar[int] = PGN_BRM
    payload_len: ClassVar[int] = 49
    spec: ClassVar[List[FieldSpec]] = []

    def to_bytes(self) -> bytes:
        cap_raw = int(round(self.capacity_ah / 0.1))
        nom_raw = int(round(self.nominal_total_voltage_v / 0.1))
        return (
            bytes([self.version_lo & 0xFF,
                   self.version_mid & 0xFF,
                   self.version_hi & 0xFF,
                   self.battery_type & 0xFF]) +
            cap_raw.to_bytes(2, "little") +
            nom_raw.to_bytes(2, "little") +
            self.manufacturer.ljust(4, b"\xFF")[:4] +
            self.battery_pack_sn.ljust(4, b"\xFF")[:4] +
            bytes([self.prod_year & 0xFF,
                   self.prod_month & 0xFF,
                   self.prod_day & 0xFF]) +
            self.charge_count.ljust(3, b"\xFF")[:3] +
            bytes([self.ownership_flag & 0xFF,
                   self.reserved & 0xFF]) +
            self.evin.ljust(17, b"\xFF")[:17] +
            self.software_version.ljust(8, b"\xFF")[:8]
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "BRM":
        if len(data) < cls.payload_len:
            raise ValueError(f"BRM needs {cls.payload_len} bytes; have {len(data)}")
        return cls(
            version_lo=data[0], version_mid=data[1], version_hi=data[2],
            battery_type=data[3],
            capacity_ah=int.from_bytes(data[4:6], "little") * 0.1,
            nominal_total_voltage_v=int.from_bytes(data[6:8], "little") * 0.1,
            manufacturer=bytes(data[8:12]),
            battery_pack_sn=bytes(data[12:16]),
            prod_year=data[16], prod_month=data[17], prod_day=data[18],
            charge_count=bytes(data[19:22]),
            ownership_flag=data[22], reserved=data[23],
            evin=bytes(data[24:41]),
            software_version=bytes(data[41:49]),
        )


@dataclass
class BMV(Frame):
    """§11.3.5 single-cell voltages — variable length, multi-frame.

    Each 2-byte slot packs SPN3101..3356: bits 0..11 = cell voltage @ 0.01 V,
    bits 12..15 = pack/group number.  cells holds (group_no, voltage_v) tuples.
    """
    cells: list = None    # list[tuple[int, float]]
    name: ClassVar[str] = "BMV"
    pgn: ClassVar[int] = PGN_BMV
    payload_len: ClassVar[int] = 0       # variable
    spec: ClassVar[List[FieldSpec]] = []

    def __post_init__(self):
        if self.cells is None:
            self.cells = []

    def to_bytes(self) -> bytes:
        out = bytearray()
        for group, voltage in self.cells:
            cell_raw = int(round(voltage / 0.01)) & 0xFFF
            packed = ((group & 0xF) << 12) | cell_raw
            out += packed.to_bytes(2, "little")
        return bytes(out)

    @classmethod
    def from_bytes(cls, data: bytes) -> "BMV":
        cells = []
        for i in range(0, len(data) - (len(data) % 2), 2):
            packed = int.from_bytes(data[i:i + 2], "little")
            cells.append(((packed >> 12) & 0xF, (packed & 0xFFF) * 0.01))
        return cls(cells=cells)


@dataclass
class BMT(Frame):
    """§11.3.6 battery temperatures — 1 byte per probe (°C, bias -50)."""
    temps_c: list = None     # list[float]
    name: ClassVar[str] = "BMT"
    pgn: ClassVar[int] = PGN_BMT
    payload_len: ClassVar[int] = 0       # variable
    spec: ClassVar[List[FieldSpec]] = []

    def __post_init__(self):
        if self.temps_c is None:
            self.temps_c = []

    def to_bytes(self) -> bytes:
        return bytes((int(round(t + 50.0)) & 0xFF) for t in self.temps_c)

    @classmethod
    def from_bytes(cls, data: bytes) -> "BMT":
        return cls(temps_c=[b - 50.0 for b in data])


@dataclass
class BSP(Frame):
    """§11.3.7 battery reserved bytes — opaque blob (private stations only)."""
    reserved: bytes = b""
    name: ClassVar[str] = "BSP"
    pgn: ClassVar[int] = PGN_BSP
    payload_len: ClassVar[int] = 16
    spec: ClassVar[List[FieldSpec]] = []

    def to_bytes(self) -> bytes:
        return self.reserved.ljust(self.payload_len, b"\xFF")[:self.payload_len]

    @classmethod
    def from_bytes(cls, data: bytes) -> "BSP":
        return cls(reserved=bytes(data))


FRAME_CLASSES: Dict[str, Type[Frame]] = {
    cls.name: cls for cls in (
        CHM, CRM, BHM, BRM, CTS, CML, CRO, BRO, BCP,
        BCL, CCS, BCS, BSM, BMV, BMT, BSP, BST,
        BSD, CSD, BEM, CEM, CST)
}

PGN_TO_NAME: Dict[int, str] = {cls.pgn: cls.name for cls in FRAME_CLASSES.values()}
