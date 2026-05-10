from charger.protocol import BHM, BRM, BCP
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, Error,
)
from config_manager import ChargerConfig


def _brm(capacity_ah: float = 100.0, nominal_v: float = 614.0) -> BRM:
    return BRM(version_lo=1, version_mid=1, version_hi=0, battery_type=2,
               capacity_ah=capacity_ah, nominal_total_voltage_v=nominal_v)


def _bcp(target_v: float = 612.0) -> BCP:
    return BCP(max_cell_voltage_v=4.20, max_charge_current_a=100.0,
               max_energy_kwh=80.0, max_total_voltage_v=720.0,
               max_temperature_c=55.0, soc=32.0,
               current_battery_voltage_v=target_v)


def _new_sm():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    return sm, now


def _names(actions):
    return [a.name for a in actions if isinstance(a, SendFrame)]


def test_entering_recognition_emits_crm_with_aa_recognition_byte():
    sm, _ = _new_sm()
    sm.start()
    actions = sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sends = [a for a in actions if isinstance(a, SendFrame) and a.name == "CRM"]
    assert len(sends) == 1
    assert sends[0].payload[0] == 0xAA   # 辨识成功


def test_recognition_timeout_5s_no_brm():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    assert sm.state == ChargeState.RECOGNITION
    now[0] = 5.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BRM" in a.detail for a in actions)
    assert sm.state == ChargeState.ERROR


def test_brm_received_advances_to_param_config_and_emits_cts_cml():
    sm, _ = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    brm = _brm()
    actions = sm.on_frame("BRM", brm)
    assert sm.state == ChargeState.PARAM_CONFIG
    sent_names = _names(actions)
    assert "CTS" in sent_names and "CML" in sent_names
    assert sm.session.brm is brm


def test_bcp_received_advances_to_precharge_and_records_target_voltage():
    sm, _ = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", _brm())
    bcp = _bcp(target_v=612.0)
    sm.on_frame("BCP", bcp)
    assert sm.state == ChargeState.PRECHARGE
    assert sm.session.bcp is bcp


def test_param_config_timeout_5s_no_bcp():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", _brm())
    assert sm.state == ChargeState.PARAM_CONFIG
    now[0] = 5.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BCP" in a.detail for a in actions)
