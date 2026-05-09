import random

from charger.protocol import (
    Frame, CHM, CRM, BHM, BRM, CTS, CML, CRO, BRO, BCP,
    BCL, CCS, BCS, BST, CST, FRAME_CLASSES,
)


def test_chm_round_trip():
    f = CHM(version_lo=1, version_mid=2, version_hi=3)
    data = f.to_bytes()
    assert len(data) == 8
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
    f = BCL(voltage_demand_v=600.0, current_demand_a=80.0,
            charge_mode=1, bms_voltage_v=612.0, soc=32)
    data = f.to_bytes()
    assert len(data) == 8
    out = BCL.from_bytes(data)
    assert abs(out.voltage_demand_v - 600.0) < 0.05
    assert abs(out.current_demand_a - 80.0) < 0.05
    assert out.charge_mode == 1
    assert abs(out.bms_voltage_v - 612.0) < 0.05
    assert out.soc == 32


def test_bcs_round_trip_with_cell_voltage():
    f = BCS(voltage_v=612.3, current_a=79.8,
            max_cell_voltage_v=4.05, soc=32, remaining_time_min=25)
    out = BCS.from_bytes(f.to_bytes())
    assert abs(out.voltage_v - 612.3) < 0.05
    assert abs(out.max_cell_voltage_v - 4.05) < 0.005


def test_bcl_current_negative_offset_bound():
    # current_demand_a allowed range with bias=-400, scale=0.1, 16-bit:
    # raw 0..65535 -> physical -400.0..6153.5
    out = BCL.from_bytes(BCL(voltage_demand_v=0.0, current_demand_a=-400.0,
                              charge_mode=1, bms_voltage_v=0.0, soc=0).to_bytes())
    assert abs(out.current_demand_a - (-400.0)) < 0.05


def test_bst_round_trip():
    f = BST(reason_bits=0x01, fault_bits=0x00000002, error_bits=0x04)
    out = BST.from_bytes(f.to_bytes())
    assert out.reason_bits == 0x01
    assert out.fault_bits == 0x00000002
    assert out.error_bits == 0x04


def test_frame_classes_registry_complete():
    assert set(FRAME_CLASSES.keys()) == {
        "CHM","CRM","BHM","BRM","CTS","CML","CRO","BRO","BCP",
        "BCL","CCS","BCS","BST","CST"}


def test_random_round_trip_bcl_1000():
    rng = random.Random(0)
    for _ in range(1000):
        v = round(rng.uniform(0, 1000), 1)
        i = round(rng.uniform(-400, 800), 1)
        soc = rng.randint(0, 100)
        f = BCL(voltage_demand_v=v, current_demand_a=i,
                charge_mode=rng.choice([1, 2]),
                bms_voltage_v=v, soc=soc)
        out = BCL.from_bytes(f.to_bytes())
        assert abs(out.voltage_demand_v - v) < 0.05
        assert abs(out.current_demand_a - i) < 0.05
        assert out.soc == soc
