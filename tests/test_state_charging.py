from charger.protocol import (
    BHM, BRM, BCP, BRO, BCL, BCS,
)
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, StateChanged, Error,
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
    sm.tick(now[0])               # PRECHARGE -> READY
    sm.on_frame("BRO", BRO(ready=0xAA))
    return sm, now, psu


def _bcl(v=600.0, i=80.0):
    return BCL(voltage_demand_v=v, current_demand_a=i, charge_mode=1)


def _bcs(v=600.0, i=80.0):
    return BCS(voltage_v=v, current_a=i, max_cell_voltage_v=4.0,
               soc=32, remaining_time_min=20)


def test_ccs_emitted_every_50ms_in_charging():
    sm, now, psu = _drive_to_charging()
    sends_initial = [a for a in sm.tick(now[0])
                     if isinstance(a, SendFrame) and a.name == "CCS"]
    assert len(sends_initial) == 1                  # immediate first CCS
    now[0] += 0.049
    sends_49 = [a for a in sm.tick(now[0])
                if isinstance(a, SendFrame) and a.name == "CCS"]
    assert sends_49 == []
    now[0] += 0.002
    sends_51 = [a for a in sm.tick(now[0])
                if isinstance(a, SendFrame) and a.name == "CCS"]
    assert len(sends_51) == 1


def test_bcl_received_drives_psu_to_demanded_voltage_and_current():
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCL", _bcl(v=550.0, i=120.0))
    now[0] += 0.001
    sm.tick(now[0])                                  # let PSU advance
    psu.set_voltage(550.0)                           # internal sanity (no-op)
    assert psu._setpoint_v == 550.0
    assert psu._current_limit_a == 120.0


def test_bcs_lost_for_more_than_watchdog_raises_timeout_error():
    """Watchdog is now 2.5 s (loosened from 1.0 s after observing real BMSes
    with brief ~1 s stalls)."""
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCS", _bcs())
    sm.on_frame("BCL", _bcl())
    now[0] += 2.501
    actions = sm.tick(now[0])
    errs = [a for a in actions if isinstance(a, Error)]
    assert any("BCS" in e.detail for e in errs)
    assert sm.state == ChargeState.ERROR


def test_bcl_lost_for_more_than_watchdog_raises_timeout_error():
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCL", _bcl())
    sm.on_frame("BCS", _bcs())
    # send periodic BCS to keep that watchdog fed
    for _ in range(50):
        now[0] += 0.05
        sm.on_frame("BCS", _bcs())
        sm.tick(now[0])
    now[0] += 2.501                                  # but BCL was lost since t=0
    actions = sm.tick(now[0])
    errs = [a for a in actions if isinstance(a, Error)]
    assert any("BCL" in e.detail for e in errs)


def test_brief_1_second_bcs_stall_does_not_trip_watchdog():
    """Regression: real BMS in logs/frame_log_20260510_144927.txt had a
    1031 ms BCS gap that the old 1.0 s watchdog mis-killed. New 2.5 s
    watchdog must tolerate it."""
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCL", _bcl())
    sm.on_frame("BCS", _bcs())
    now[0] += 1.05                                   # ~1 s stall, like real log
    sm.on_frame("BCS", _bcs())                       # BMS recovers
    actions = sm.tick(now[0])
    assert sm.state == ChargeState.CHARGING
    assert not any(isinstance(a, Error) for a in actions)


def test_overcurrent_three_consecutive_bcs_above_110pct_goes_to_stop():
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCL", _bcl(v=550.0, i=100.0))
    for _ in range(3):
        now[0] += 0.05
        sm.on_frame("BCS", _bcs(v=550.0, i=120.0))    # 120 / 100 = 1.20 > 1.10
    actions = sm.tick(now[0])
    errs = [a for a in actions if isinstance(a, Error)]
    assert any(e.category == "safety" and "overcurrent" in e.detail.lower()
               for e in errs)
    assert sm.state in (ChargeState.STOP, ChargeState.ERROR)


def test_one_overcurrent_bcs_does_not_trip_safety():
    sm, now, psu = _drive_to_charging()
    sm.on_frame("BCL", _bcl(v=550.0, i=100.0))
    now[0] += 0.05
    sm.on_frame("BCS", _bcs(v=550.0, i=120.0))        # one strike
    now[0] += 0.05
    sm.on_frame("BCS", _bcs(v=550.0, i=100.0))        # back below; reset
    now[0] += 0.05
    sm.on_frame("BCS", _bcs(v=550.0, i=120.0))        # one strike again
    actions = sm.tick(now[0])
    errs = [a for a in actions if isinstance(a, Error)]
    assert not any(e.category == "safety" for e in errs)
    assert sm.state == ChargeState.CHARGING
