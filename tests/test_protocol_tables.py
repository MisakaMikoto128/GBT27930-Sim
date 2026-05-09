import pytest

from charger.protocol_tables import (
    ADDR_CHARGER_DEFAULT, ADDR_BMS_DEFAULT,
    PGN_CHM, PGN_CRM, PGN_BHM, PGN_BRM,
    PGN_CTS, PGN_CML, PGN_CRO, PGN_BRO, PGN_BCP,
    PGN_BCL, PGN_CCS, PGN_BCS, PGN_BST, PGN_CST,
    PGN_TP_CM, PGN_TP_DT,
    FieldSpec, pack_fields, unpack_fields,
)


def test_default_addresses():
    assert ADDR_CHARGER_DEFAULT == 0x56
    assert ADDR_BMS_DEFAULT == 0xF4


def test_pgn_constants_all_in_29bit_range():
    for pgn in (PGN_CHM, PGN_CRM, PGN_BHM, PGN_BRM,
                PGN_CTS, PGN_CML, PGN_CRO, PGN_BRO, PGN_BCP,
                PGN_BCL, PGN_CCS, PGN_BCS, PGN_BST, PGN_CST,
                PGN_TP_CM, PGN_TP_DT):
        assert 0 <= pgn <= 0x3FFFF, f"PGN {pgn:#x} out of 18-bit range"


def test_pack_unpack_uint8_unscaled():
    spec = [FieldSpec("x", 0, 1)]
    data = pack_fields(spec, 8, x=42)
    assert data == bytes([42, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF])
    out = unpack_fields(spec, data)
    assert out == {"x": 42.0}


def test_pack_unpack_uint16_le_with_scale_and_bias():
    # BCL current_demand pattern: scale 0.1, bias -400, length 2
    spec = [FieldSpec("i", 0, 2, scale=0.1, bias=-400.0)]
    data = pack_fields(spec, 8, i=80.0)   # raw = (80 - (-400))/0.1 = 4800 = 0x12C0
    assert data[0] == 0xC0 and data[1] == 0x12
    out = unpack_fields(spec, data)
    assert out["i"] == 80.0


def test_pack_unpack_two_fields_disjoint_offsets():
    spec = [
        FieldSpec("v", 0, 2, scale=0.1, bias=0.0),     # voltage 0.1V/bit
        FieldSpec("mode", 4, 1),
    ]
    data = pack_fields(spec, 8, v=512.5, mode=2)
    out = unpack_fields(spec, data)
    assert abs(out["v"] - 512.5) < 1e-6
    assert abs(out["mode"] - 2.0) < 1e-6


def test_unpack_ignores_unfilled_bytes():
    spec = [FieldSpec("v", 2, 2, scale=0.1)]
    data = bytes([0xFF, 0xFF, 0x10, 0x27, 0xFF, 0xFF, 0xFF, 0xFF])
    out = unpack_fields(spec, data)
    assert abs(out["v"] - 1000.0) < 1e-6   # 0x2710 * 0.1


def test_pack_rejects_field_exceeding_payload_len():
    spec = [FieldSpec("v", 7, 2, scale=0.1)]
    with pytest.raises(ValueError, match="exceeds payload_len"):
        pack_fields(spec, 8, v=10.0)
