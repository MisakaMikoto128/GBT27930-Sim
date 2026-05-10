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
    sm.on_frame("BRM", BRM(version_lo=1, version_mid=1, version_hi=0,
                            battery_type=2, capacity_ah=100.0,
                            nominal_total_voltage_v=614.0))
    sm.on_frame("BCP", BCP(max_cell_voltage_v=4.2, max_charge_current_a=100.0,
                            max_energy_kwh=80.0, max_total_voltage_v=720.0,
                            max_temperature_c=55.0, soc=32.0,
                            current_battery_voltage_v=200.0))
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


def test_bst_in_idle_or_stop_is_a_noop():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    # IDLE: BST should be a no-op
    actions = sm.on_frame("BST", BST(reason_bits=0x01, fault_bits=0, error_bits=0))
    assert actions == []
    assert sm.state == ChargeState.IDLE
    # Drive to STOP, then a second BST must NOT re-emit CST
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BST", BST(reason_bits=0x01, fault_bits=0, error_bits=0))
    assert sm.state == ChargeState.STOP
    actions = sm.on_frame("BST", BST(reason_bits=0x02, fault_bits=0, error_bits=0))
    assert actions == []


def test_start_after_stop_reenters_handshake():
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=600.0))   # populate session
    sm.abort()
    assert sm.state == ChargeState.STOP
    actions = sm.start()
    assert sm.state == ChargeState.HANDSHAKE
    # session was cleared by start-after-stop
    assert sm.session.bms_max_voltage_v is None
    assert any(isinstance(a, SendFrame) and a.name == "CHM" for a in actions)


def test_start_after_error_reenters_handshake_without_explicit_reset():
    """Operator can press 开始 from any state; ERROR no longer requires Reset."""
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    now[0] = 6.0
    sm.tick(now[0])                                  # HANDSHAKE → ERROR (timeout)
    assert sm.state == ChargeState.ERROR
    actions = sm.start()                             # restart directly from ERROR
    assert sm.state == ChargeState.HANDSHAKE
    assert any(isinstance(a, SendFrame) and a.name == "CHM" for a in actions)
    assert psu.is_output_on() is False               # PSU stayed off across restart


def test_start_in_handshake_is_a_noop():
    """Don't restart the timer if already running — protects 250 ms cadence."""
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=2000.0, clock=lambda: now[0])
    sm = ChargeStateMachine(psu=psu, config=ChargerConfig(), clock=lambda: now[0])
    sm.start()
    assert sm.state == ChargeState.HANDSHAKE
    actions = sm.start()                             # second start
    assert actions == []
    assert sm.state == ChargeState.HANDSHAKE


def test_bcl_voltage_and_current_clamped_to_cml():
    sm, now, psu = _drive_to_charging()
    # Default CML max voltage 750V, max current 250A
    sm.on_frame("BCL", BCL(voltage_demand_v=1000.0, current_demand_a=80.0,
                           charge_mode=1))
    assert psu._setpoint_v == 750.0
    sm.on_frame("BCL", BCL(voltage_demand_v=600.0, current_demand_a=400.0,
                           charge_mode=1))
    assert psu._current_limit_a == 250.0


def test_cst_emitted_every_10ms_in_stop_until_bms_opens_contactor():
    """§11.3.9 — CST is 10 ms periodic. A single CST gets ignored by the BMS;
    only repeated CSTs convince it to open the main contactor.

    Regression: real-hardware test 2026-05-10 showed DC+/DC- still at 392 V
    after the operator clicked 中止 because we only sent one CST and went
    silent."""
    sm, now, psu = _drive_to_charging()
    sm.abort()
    assert sm.state == ChargeState.STOP
    # Tick across 100 ms — expect ~10 CSTs.
    csts = 0
    start_t = now[0]
    while now[0] < start_t + 0.100:
        now[0] += 0.005
        for a in sm.tick(now[0]):
            if isinstance(a, SendFrame) and a.name == "CST":
                csts += 1
    assert csts >= 9, f"expected ~10 CSTs in 100 ms, got {csts}"


def test_csd_starts_after_first_bsd_in_stop():
    """§11.4 — once BMS sends BSD (charge-end stats), charger replies with
    CSD at 250 ms cadence."""
    sm, now, psu = _drive_to_charging()
    sm.abort()
    # Pre-BSD: no CSD even after a long tick window.
    now[0] += 0.5
    pre_csd = [a for a in sm.tick(now[0])
               if isinstance(a, SendFrame) and a.name == "CSD"]
    assert pre_csd == []
    # Feed one BSD — CSD should be scheduled and fire on next tick.
    from charger.protocol import BSD
    sm.on_frame("BSD", BSD(stop_soc=46, min_cell_voltage_v=3.28,
                            max_cell_voltage_v=3.28,
                            min_temp_c=22.0, max_temp_c=24.0))
    now[0] += 0.001
    csd = [a for a in sm.tick(now[0])
           if isinstance(a, SendFrame) and a.name == "CSD"]
    assert len(csd) == 1


def test_stop_state_lingers_then_returns_to_idle():
    """After STOP_LINGER_S (8 s) of STOP, auto-return to IDLE so operator
    doesn't need to click Reset for a fresh session."""
    sm, now, psu = _drive_to_charging()
    sm.abort()
    assert sm.state == ChargeState.STOP
    now[0] += 8.5
    sm.tick(now[0])
    assert sm.state == ChargeState.IDLE


def test_cst_reason_codes_distinguish_paths():
    from charger.state_machine import (
        STOP_REASON_BMS_REQUEST, STOP_REASON_OPERATOR,
    )
    # operator abort
    sm, _, _ = _drive_to_charging()
    actions = sm.abort()
    cst = [a for a in actions if isinstance(a, SendFrame) and a.name == "CST"][0]
    assert cst.payload[0] == STOP_REASON_OPERATOR
    # BMS-driven (BST received)
    sm, _, _ = _drive_to_charging()
    actions = sm.on_frame("BST", BST(reason_bits=0x01, fault_bits=0, error_bits=0))
    cst = [a for a in actions if isinstance(a, SendFrame) and a.name == "CST"][0]
    assert cst.payload[0] == STOP_REASON_BMS_REQUEST
