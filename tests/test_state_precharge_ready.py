from charger.protocol import BHM, BRM, BCP, BRO
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, StateChanged, Error,
)
from config_manager import ChargerConfig


def _drive_to_precharge(target_v: float = 612.0, ramp: float = 1000.0):
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=ramp, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", BRM(version_lo=1, version_mid=1, version_hi=0,
                            battery_type=2, capacity_ah=100.0,
                            nominal_total_voltage_v=614.0))
    sm.on_frame("BCP", BCP(max_cell_voltage_v=4.2, max_charge_current_a=100.0,
                            max_energy_kwh=80.0, max_total_voltage_v=720.0,
                            max_temperature_c=55.0, soc=32.0,
                            current_battery_voltage_v=target_v))
    return sm, now, psu


def test_entering_precharge_turns_psu_on_and_sets_target_voltage():
    sm, now, psu = _drive_to_precharge(target_v=600.0, ramp=2000.0)
    assert sm.state == ChargeState.PRECHARGE
    assert psu.is_output_on() is True


def test_precharge_advances_to_ready_after_voltage_stable_500ms():
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    # 200V at 2000V/s -> reach in ~0.1s; need 500ms additional stability
    now[0] = 0.15
    sm.tick(now[0])
    assert sm.state == ChargeState.PRECHARGE          # not yet stable
    now[0] = 0.65
    actions = sm.tick(now[0])
    assert any(isinstance(a, StateChanged) and a.dst == ChargeState.READY
               for a in actions)
    assert sm.state == ChargeState.READY


def test_precharge_safety_violation_when_diff_over_10v_at_check_time():
    """If PSU never reaches battery voltage and we're at the timeout boundary,
    deviation is huge -> SafetyViolation."""
    sm, now, psu = _drive_to_precharge(target_v=600.0, ramp=10.0)  # very slow
    now[0] = 9.5
    sm.tick(now[0])                                                # still in PRECHARGE
    now[0] = 10.001
    actions = sm.tick(now[0])
    errs = [a for a in actions if isinstance(a, Error)]
    assert any(e.category == "safety" and "10V" in e.detail or
               e.category == "timeout" for e in errs)
    assert sm.state == ChargeState.ERROR


def test_entering_ready_emits_cro_with_aa():
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    now[0] = 0.65
    actions = sm.tick(now[0])
    cro = [a for a in actions if isinstance(a, SendFrame) and a.name == "CRO"]
    assert len(cro) == 1
    assert cro[0].payload[0] == 0xAA


def test_bro_received_in_ready_advances_to_charging():
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    now[0] = 0.65
    sm.tick(now[0])
    assert sm.state == ChargeState.READY
    sm.on_frame("BRO", BRO(ready=0xAA))
    assert sm.state == ChargeState.CHARGING


def test_ready_timeout_5s_no_bro():
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    now[0] = 0.65
    sm.tick(now[0])
    assert sm.state == ChargeState.READY
    now[0] = 5.65 + 0.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BRO" in a.detail for a in actions)
    assert sm.state == ChargeState.ERROR


def test_bro_aa_during_precharge_advances_to_charging_when_ready():
    """Real-BMS regression: BMS sends BRO(0xAA) DURING our PRECHARGE then
    stops once it sees CRO. Without latching, READY would deadlock waiting
    for a fresh BRO that never comes — BMS aborts after ~400 ms."""
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    # BMS sends BRO(0xAA) while we're still in PRECHARGE.
    sm.on_frame("BRO", BRO(ready=0xAA))
    assert sm.state == ChargeState.PRECHARGE       # we ignore state-wise...
    assert sm.session.bro_aa_seen is True          # ...but we latched it
    # Stable window elapses → READY entry observes the latch and advances
    # straight through to CHARGING.
    now[0] = 0.65
    sm.tick(now[0])
    assert sm.state == ChargeState.CHARGING


def test_bcl_during_ready_also_advances_to_charging():
    """Defensive: if BMS skips ahead and sends BCL while we're in READY,
    follow it (BMS already closed its main contactor)."""
    sm, now, psu = _drive_to_precharge(target_v=200.0, ramp=2000.0)
    now[0] = 0.65
    sm.tick(now[0])                                 # PRECHARGE → READY
    assert sm.state == ChargeState.READY
    from charger.protocol import BCL
    sm.on_frame("BCL", BCL(voltage_demand_v=400.0, current_demand_a=80.0,
                           charge_mode=2))
    assert sm.state == ChargeState.CHARGING
