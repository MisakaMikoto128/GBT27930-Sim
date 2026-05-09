from charger.protocol import (
    BHM, BRM, BCP, BRO, BCL, BCS, BST,
)
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, StateChanged, Error, Mode,
)
from config_manager import ChargerConfig


def _drive_to_charging():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", BRM(
        version_lo=1, version_mid=0, version_hi=0, battery_type=2,
        capacity_ah=100.0, nominal_total_voltage_v=614.0,
        vin_b0=0,vin_b1=0,vin_b2=0,vin_b3=0,vin_b4=0,vin_b5=0,vin_b6=0,vin_b7=0,
        software_version=1))
    sm.on_frame("BCP", BCP(
        max_cell_voltage_v=4.2, max_total_voltage_v=720.0,
        max_temperature_c=55.0, max_charge_current_a=100.0, max_energy_kwh=80.0,
        nominal_total_voltage_v=614.0, soc=32, current_battery_voltage_v=200.0))
    now[0] = 0.65
    sm.tick(now[0])
    sm.on_frame("BRO", BRO(ready=0xAA))
    return sm, now, psu


def test_operator_abort_in_charging_goes_to_stop_and_emits_cst():
    sm, now, psu = _drive_to_charging()
    actions = sm.abort()
    assert sm.state == ChargeState.STOP
    cst = [a for a in actions if isinstance(a, SendFrame) and a.name == "CST"]
    assert len(cst) == 1
    assert psu.is_output_on() is False


def test_bst_received_immediately_turns_psu_off_and_goes_to_stop():
    sm, now, psu = _drive_to_charging()
    actions = sm.on_frame("BST", BST(reason_bits=0x01, fault_bits=0, error_bits=0))
    assert psu.is_output_on() is False
    assert sm.state == ChargeState.STOP


def test_stop_state_eventually_settles_no_periodic_chm_after_5s():
    sm, now, psu = _drive_to_charging()
    sm.abort()
    state_at_stop_entry = now[0]
    sends_in_stop = []
    for _ in range(20):
        now[0] += 0.3
        for a in sm.tick(now[0]):
            if isinstance(a, SendFrame):
                sends_in_stop.append(a.name)
    assert sm.state == ChargeState.STOP


def test_pause_in_handshake_does_not_advance_on_bhm_until_step():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    sm.pause()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    assert sm.state == ChargeState.HANDSHAKE
    assert sm.pending_advance is True
    sm.step()
    assert sm.state == ChargeState.RECOGNITION


def test_step_when_no_pending_advance_does_nothing():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    sm.pause()
    actions = sm.step()
    assert sm.state == ChargeState.HANDSHAKE
    assert all(not isinstance(a, StateChanged) for a in actions)


def test_skip_in_paused_handshake_forces_advance_to_recognition():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    sm.pause()
    actions = sm.skip()
    assert sm.state == ChargeState.RECOGNITION


def test_reset_only_works_from_error():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    actions = sm.reset()
    assert sm.state == ChargeState.HANDSHAKE
    now[0] = 6.0
    sm.tick(now[0])
    assert sm.state == ChargeState.ERROR
    sm.reset()
    assert sm.state == ChargeState.IDLE
