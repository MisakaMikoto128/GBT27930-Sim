import random

from charger.protocol import (
    CHM, CRM, BHM, BRM, CTS, CML, CRO, BRO, BCP,
    BCL, CCS, BCS, BST, CST, FRAME_CLASSES,
)


def test_chm_round_trip():
    f = CHM(version_lo=1, version_mid=2, version_hi=3)
    data = f.to_bytes()
    assert len(data) == 3                     # §11.1.1: 3-byte payload
    out = CHM.from_bytes(data)
    assert out.version_lo == 1 and out.version_mid == 2 and out.version_hi == 3


def test_crm_recognition_byte():
    data = CRM(recognition=0xAA, charger_sn_lo=0, region_code=0).to_bytes()
    assert data[0] == 0xAA


def test_cml_signed_offset_current():
    f = CML(max_voltage_v=750.0, min_voltage_v=200.0,
            max_current_a=250.0, min_current_a=0.0)
    out = CML.from_bytes(f.to_bytes())
    assert abs(out.max_current_a - 250.0) < 0.05
    assert abs(out.min_current_a - 0.0) < 0.05


def test_bcl_round_trip():
    f = BCL(voltage_demand_v=600.0, current_demand_a=80.0, charge_mode=1)
    data = f.to_bytes()
    assert len(data) == 5                     # §11.3.1: 5-byte payload
    out = BCL.from_bytes(data)
    assert abs(out.voltage_demand_v - 600.0) < 0.05
    assert abs(out.current_demand_a - 80.0) < 0.05
    assert out.charge_mode == 1


def test_bcs_round_trip_with_packed_cell_voltage():
    """BCS bytes 4-5 pack 12-bit cell voltage + 4-bit pack number (SPN3077)."""
    f = BCS(voltage_v=612.3, current_a=79.8,
            max_cell_voltage_v=4.05, max_cell_pack_no=0xF,
            soc=32, remaining_time_min=25)
    out = BCS.from_bytes(f.to_bytes())
    assert abs(out.voltage_v - 612.3) < 0.05
    assert abs(out.current_a - 79.8) < 0.05
    assert abs(out.max_cell_voltage_v - 4.05) < 0.005
    assert out.max_cell_pack_no == 0xF
    assert out.soc == 32
    assert out.remaining_time_min == 25


def test_bcl_current_negative_offset_bound():
    # current_demand_a allowed range with bias=-400, scale=0.1, 16-bit:
    # raw 0..65535 -> physical -400.0..6153.5
    out = BCL.from_bytes(BCL(voltage_demand_v=0.0, current_demand_a=-400.0,
                              charge_mode=1).to_bytes())
    assert abs(out.current_demand_a - (-400.0)) < 0.05


def test_bst_round_trip():
    f = BST(reason_bits=0x01, fault_bits=0x0002, error_bits=0x04)
    out = BST.from_bytes(f.to_bytes())
    assert out.reason_bits == 0x01
    assert out.fault_bits == 0x0002
    assert out.error_bits == 0x04


def test_cts_bcd_round_trip():
    """§11.2.2: 7-byte payload, BCD encoded; year split as YY then CC."""
    f = CTS(second=42, minute=15, hour=9, day=10, month=5, year=2026)
    data = f.to_bytes()
    assert len(data) == 7
    assert data[0] == 0x42 and data[1] == 0x15 and data[2] == 0x09
    assert data[5] == 0x26 and data[6] == 0x20    # year 2026 -> YY=26, CC=20
    out = CTS.from_bytes(data)
    assert out.year == 2026 and out.month == 5 and out.day == 10
    assert out.hour == 9 and out.minute == 15 and out.second == 42


def test_brm_round_trip_with_evin_and_software_version():
    """§11.1.4: 49-byte payload with byte-array fields."""
    f = BRM(version_lo=1, version_mid=1, version_hi=0,
            battery_type=0x02, capacity_ah=100.0,
            nominal_total_voltage_v=614.0,
            evin=b"LSVAA1234567ABCDE",
            software_version=b"FW.01.00")
    data = f.to_bytes()
    assert len(data) == 49
    out = BRM.from_bytes(data)
    assert out.battery_type == 0x02
    assert abs(out.capacity_ah - 100.0) < 0.1
    assert abs(out.nominal_total_voltage_v - 614.0) < 0.1
    assert out.evin == b"LSVAA1234567ABCDE"
    assert out.software_version == b"FW.01.00"


def test_frame_classes_registry_complete():
    assert set(FRAME_CLASSES.keys()) == {
        "CHM", "CRM", "BHM", "BRM", "CTS", "CML", "CRO", "BRO", "BCP",
        "BCL", "CCS", "BCS", "BST", "CST"}


def test_random_round_trip_bcl_1000():
    rng = random.Random(0)
    for _ in range(1000):
        v = round(rng.uniform(0, 1000), 1)
        i = round(rng.uniform(-400, 800), 1)
        f = BCL(voltage_demand_v=v, current_demand_a=i,
                charge_mode=rng.choice([1, 2]))
        out = BCL.from_bytes(f.to_bytes())
        assert abs(out.voltage_demand_v - v) < 0.05
        assert abs(out.current_demand_a - i) < 0.05
