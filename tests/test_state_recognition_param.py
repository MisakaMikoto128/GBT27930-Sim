from charger.protocol import BHM, BRM, BCP
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, StateChanged, Error,
)
from config_manager import ChargerConfig


def _drive_to_recognition(sm, now):
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))


def _new_sm():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    return sm, now


def _names(actions):
    return [a.name for a in actions if isinstance(a, SendFrame)]


def test_entering_recognition_emits_crm_with_aa_recognition_byte():
    sm, now = _new_sm()
    sm.start()
    actions = sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sends = [a for a in actions if isinstance(a, SendFrame) and a.name == "CRM"]
    assert len(sends) == 1
    assert sends[0].payload[0] == 0xAA   # 辨识成功


def test_recognition_timeout_5s_no_brm():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    state_at_entry = sm.state
    assert state_at_entry == ChargeState.RECOGNITION
    now[0] = 5.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BRM" in a.detail for a in actions)
    assert sm.state == ChargeState.ERROR


def test_brm_received_advances_to_param_config_and_emits_cts_cml():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    brm = BRM(version_lo=1, version_mid=0, version_hi=0,
              battery_type=2, capacity_ah=100.0, nominal_total_voltage_v=614.0,
              vin_b0=0x4C, vin_b1=0x53, vin_b2=0x56, vin_b3=0x46,
              vin_b4=0x44, vin_b5=0x55, vin_b6=0x4F, vin_b7=0x55,
              software_version=1)
    actions = sm.on_frame("BRM", brm)
    assert sm.state == ChargeState.PARAM_CONFIG
    sent_names = _names(actions)
    assert "CTS" in sent_names and "CML" in sent_names
    assert sm.session.brm is brm


def test_bcp_received_advances_to_precharge_and_records_target_voltage():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", BRM(
        version_lo=1, version_mid=0, version_hi=0, battery_type=2,
        capacity_ah=100.0, nominal_total_voltage_v=614.0,
        vin_b0=0,vin_b1=0,vin_b2=0,vin_b3=0,vin_b4=0,vin_b5=0,vin_b6=0,vin_b7=0,
        software_version=1))
    bcp = BCP(max_cell_voltage_v=4.20, max_total_voltage_v=720.0,
              max_temperature_c=55.0, max_charge_current_a=100.0,
              max_energy_kwh=80.0, nominal_total_voltage_v=614.0,
              soc=32, current_battery_voltage_v=612.0)
    sm.on_frame("BCP", bcp)
    assert sm.state == ChargeState.PRECHARGE
    assert sm.session.bcp is bcp


def test_param_config_timeout_5s_no_bcp():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", BRM(
        version_lo=1, version_mid=0, version_hi=0, battery_type=2,
        capacity_ah=100.0, nominal_total_voltage_v=614.0,
        vin_b0=0,vin_b1=0,vin_b2=0,vin_b3=0,vin_b4=0,vin_b5=0,vin_b6=0,vin_b7=0,
        software_version=1))
    assert sm.state == ChargeState.PARAM_CONFIG
    now[0] = 5.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BCP" in a.detail for a in actions)
