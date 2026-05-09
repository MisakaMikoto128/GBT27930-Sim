"""Frame dataclasses for GB/T 27930-2015 messages.

Every concrete frame class:
  - has class attrs `name`, `pgn`, `payload_len`, `spec`
  - exposes `to_bytes() -> bytes` and `from_bytes(data) -> Self`
The registry `FRAME_CLASSES` maps name -> class for generic dispatch.

NOTE: do NOT add `from __future__ import annotations` to this file.
With that import, `dataclasses.fields(cls)[i].type` returns a string
such as `'int'` rather than the actual type object `int`, which would
break the `df.type is int` cast in `from_bytes`.  All type annotations
here are simple `int` / `float` — no forward references required.
"""

from dataclasses import dataclass, fields as dc_fields
from typing import ClassVar, Dict, List, Type

from charger.protocol_tables import (
    FieldSpec, FRAME_SPECS, FRAME_LENGTHS,
    PGN_CHM, PGN_CRM, PGN_BHM, PGN_BRM,
    PGN_CTS, PGN_CML, PGN_CRO, PGN_BRO, PGN_BCP,
    PGN_BCL, PGN_CCS, PGN_BCS, PGN_BST, PGN_CST,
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


def _frame_class(name: str, pgn: int, fields: list) -> Type[Frame]:
    """Build a dataclass that mirrors the FRAME_SPECS layout for `name`."""
    spec = FRAME_SPECS[name]
    payload_len = FRAME_LENGTHS[name]
    # field order must match the spec for sanity
    spec_names = [f.name for f in spec]
    field_names = [n for n, _ in fields]
    assert spec_names == field_names, (
        f"{name}: dataclass fields {field_names} do not match spec {spec_names}")

    cls = dataclass(type(name, (Frame,), {
        "__annotations__": {n: t for n, t in fields},
        "name": name,
        "pgn": pgn,
        "payload_len": payload_len,
        "spec": spec,
    }))
    return cls


# Each subclass declares its python field types. Order MUST match FRAME_SPECS.

CHM = _frame_class("CHM", PGN_CHM, [
    ("version_lo", int), ("version_mid", int), ("version_hi", int),
])

CRM = _frame_class("CRM", PGN_CRM, [
    ("recognition", int), ("charger_sn_lo", int), ("region_code", int),
])

BHM = _frame_class("BHM", PGN_BHM, [
    ("max_battery_voltage_v", float),
])

BRM = _frame_class("BRM", PGN_BRM, [
    ("version_lo", int), ("version_mid", int), ("version_hi", int),
    ("battery_type", int), ("capacity_ah", float),
    ("nominal_total_voltage_v", float),
    ("vin_b0", int), ("vin_b1", int), ("vin_b2", int), ("vin_b3", int),
    ("vin_b4", int), ("vin_b5", int), ("vin_b6", int), ("vin_b7", int),
    ("software_version", int),
])

CTS = _frame_class("CTS", PGN_CTS, [
    ("year", int), ("month", int), ("day", int),
    ("hour", int), ("minute", int), ("second", int),
])

CML = _frame_class("CML", PGN_CML, [
    ("max_voltage_v", float), ("min_voltage_v", float),
    ("max_current_a", float), ("min_current_a", float),
])

CRO = _frame_class("CRO", PGN_CRO, [("ready", int)])
BRO = _frame_class("BRO", PGN_BRO, [("ready", int)])

BCP = _frame_class("BCP", PGN_BCP, [
    ("max_cell_voltage_v", float),
    ("max_total_voltage_v", float),
    ("max_temperature_c", float),
    ("max_charge_current_a", float),
    ("max_energy_kwh", float),
    ("nominal_total_voltage_v", float),
    ("soc", int),
    ("current_battery_voltage_v", float),
])

BCL = _frame_class("BCL", PGN_BCL, [
    ("voltage_demand_v", float), ("current_demand_a", float),
    ("charge_mode", int), ("bms_voltage_v", float), ("soc", int),
])

CCS = _frame_class("CCS", PGN_CCS, [
    ("voltage_v", float), ("current_a", float),
    ("charge_time_min", int), ("remaining_time_min", int),
])

BCS = _frame_class("BCS", PGN_BCS, [
    ("voltage_v", float), ("current_a", float),
    ("max_cell_voltage_v", float), ("soc", int), ("remaining_time_min", int),
])

BST = _frame_class("BST", PGN_BST, [
    ("reason_bits", int), ("fault_bits", int), ("error_bits", int),
])

CST = _frame_class("CST", PGN_CST, [
    ("reason_bits", int), ("fault_bits", int), ("error_bits", int),
])


FRAME_CLASSES: Dict[str, Type[Frame]] = {
    cls.name: cls for cls in (
        CHM, CRM, BHM, BRM, CTS, CML, CRO, BRO, BCP,
        BCL, CCS, BCS, BST, CST)
}

PGN_TO_NAME: Dict[int, str] = {cls.pgn: cls.name for cls in FRAME_CLASSES.values()}
