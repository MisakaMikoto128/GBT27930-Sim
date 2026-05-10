import random

from charger.protocol import (
    CHM, CRM, BHM, BRM, CTS, CML, CRO, BRO, BCP,
    BCL, CCS, BCS, BSM, BMV, BMT, BSP, BST,
    BSD, CSD, BEM, CEM, CST, FRAME_CLASSES,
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
    """§11.2.2 表 13 example: '2019-10-11 15:20:13' → byte1=13H, byte2=20H,
    byte3=15H, byte4=11H, byte5=10H, byte6=20H (CC), byte7=19H (YY).
    Year is HIGH-half-FIRST on the wire."""
    f = CTS(second=13, minute=20, hour=15, day=11, month=10, year=2019)
    data = f.to_bytes()
    assert len(data) == 7
    assert data[0] == 0x13 and data[1] == 0x20 and data[2] == 0x15
    assert data[3] == 0x11 and data[4] == 0x10
    assert data[5] == 0x20 and data[6] == 0x19    # CC=20 then YY=19
    out = CTS.from_bytes(data)
    assert out.year == 2019 and out.month == 10 and out.day == 11
    assert out.hour == 15 and out.minute == 20 and out.second == 13


def test_cts_year_2026_high_half_first():
    """Regression: was emitting LOW half first (BCD 26 then 20), which the
    BMS interpreted as year 2620 and silently rejected."""
    f = CTS(second=0, minute=0, hour=0, day=1, month=1, year=2026)
    data = f.to_bytes()
    assert data[5] == 0x20 and data[6] == 0x26   # CC=20 then YY=26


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
    """All 22 application messages from GB/T 27930-2015 §11."""
    assert set(FRAME_CLASSES.keys()) == {
        "CHM", "CRM", "BHM", "BRM", "CTS", "CML", "CRO", "BRO", "BCP",
        "BCL", "CCS", "BCS", "BSM", "BMV", "BMT", "BSP", "BST",
        "BSD", "CSD", "BEM", "CEM", "CST"}


def test_bsd_round_trip_matches_bms_log():
    """User-reported BSD frame: 2E 48 01 48 01 48 4A FF (last byte = CAN pad)."""
    raw = bytes([0x2E, 0x48, 0x01, 0x48, 0x01, 0x48, 0x4A, 0xFF])
    out = BSD.from_bytes(raw)
    assert out.stop_soc == 0x2E                       # 46%
    assert abs(out.min_cell_voltage_v - 3.28) < 0.005
    assert abs(out.max_cell_voltage_v - 3.28) < 0.005
    assert out.min_temp_c == 0x48 - 50                # 22°C
    assert out.max_temp_c == 0x4A - 50                # 24°C


def test_bsm_round_trip():
    f = BSM(max_cell_voltage_no=42, max_cell_temp_c=35.0,
            max_temp_probe_no=3, min_cell_temp_c=20.0,
            min_temp_probe_no=7,
            status_bits_1=0x00, status_bits_2=0x40)   # charge_allow=01
    out = BSM.from_bytes(f.to_bytes())
    assert out.max_cell_voltage_no == 42
    assert out.max_cell_temp_c == 35.0
    assert out.min_temp_probe_no == 7


def test_csd_round_trip():
    f = CSD(charge_time_min=125, output_energy_kwh=42.5,
            charger_sn=0xDEADBEEF)
    out = CSD.from_bytes(f.to_bytes())
    assert out.charge_time_min == 125
    assert abs(out.output_energy_kwh - 42.5) < 0.05
    assert out.charger_sn == 0xDEADBEEF


def test_bmv_packed_cell_array():
    """BMV cells are 12-bit voltage + 4-bit group, little-endian."""
    f = BMV(cells=[(0, 3.30), (0, 3.31), (1, 3.29)])
    data = f.to_bytes()
    assert len(data) == 6
    out = BMV.from_bytes(data)
    assert len(out.cells) == 3
    assert out.cells[0][0] == 0 and abs(out.cells[0][1] - 3.30) < 0.005
    assert out.cells[2][0] == 1 and abs(out.cells[2][1] - 3.29) < 0.005


def test_bmt_temperature_array():
    f = BMT(temps_c=[20.0, 21.0, 22.0, 23.0])
    data = f.to_bytes()
    assert data == bytes([70, 71, 72, 73])             # raw = °C + 50
    out = BMT.from_bytes(data)
    assert out.temps_c == [20.0, 21.0, 22.0, 23.0]


def test_bem_cem_round_trip():
    bem = BEM(crm_timeout_bits=0x05, cml_cro_bits=0x00,
              ccs_cst_bits=0x00, csd_reserved_bits=0xFC)
    assert BEM.from_bytes(bem.to_bytes()).crm_timeout_bits == 0x05
    cem = CEM(brm_bits=0xFC, bcp_bro_bits=0x00,
              bcs_bcl_bst_bits=0x00, bsd_bsm_bits=0xFC)
    assert CEM.from_bytes(cem.to_bytes()).brm_bits == 0xFC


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
