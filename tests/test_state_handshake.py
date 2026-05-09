from charger.protocol import BHM, CHM
from charger.power_supply import MockPowerSupply
from charger.state_machine import (
    ChargeState, ChargeStateMachine, SendFrame, StateChanged, Error,
)
from config_manager import ChargerConfig


def _new_sm():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: now[0])
    cfg = ChargerConfig()
    sm = ChargeStateMachine(psu=psu, config=cfg, clock=lambda: now[0])
    return sm, now


def _send_frames(actions):
    return [a for a in actions if isinstance(a, SendFrame)]


def _state_changes(actions):
    return [a for a in actions if isinstance(a, StateChanged)]


def test_initial_state_is_idle():
    sm, _ = _new_sm()
    assert sm.state == ChargeState.IDLE


def test_start_transitions_to_handshake_and_emits_first_chm():
    sm, _ = _new_sm()
    actions = sm.start()
    states = _state_changes(actions)
    sends  = _send_frames(actions)
    assert any(s.dst == ChargeState.HANDSHAKE for s in states)
    assert any(s.name == "CHM" for s in sends)


def test_chm_repeats_every_250ms_in_handshake():
    sm, now = _new_sm()
    sm.start()
    sends_at_0 = _send_frames(sm.tick(now[0]))
    chm_count_initial = sum(1 for s in sends_at_0 if s.name == "CHM")
    now[0] = 0.249
    chm_count_249ms = sum(1 for s in _send_frames(sm.tick(now[0])) if s.name == "CHM")
    assert chm_count_249ms == 0
    now[0] = 0.250
    chm_count_250ms = sum(1 for s in _send_frames(sm.tick(now[0])) if s.name == "CHM")
    assert chm_count_250ms == 1
    now[0] = 0.500
    chm_count_500ms = sum(1 for s in _send_frames(sm.tick(now[0])) if s.name == "CHM")
    assert chm_count_500ms == 1


def test_bhm_received_advances_to_recognition_and_records_max_voltage():
    sm, _ = _new_sm()
    sm.start()
    bhm = BHM(max_battery_voltage_v=750.0)
    actions = sm.on_frame("BHM", bhm)
    assert sm.state == ChargeState.RECOGNITION
    assert sm.session.bms_max_voltage_v == 750.0


def test_handshake_timeout_5s_emits_error_and_goes_to_error_state():
    sm, now = _new_sm()
    sm.start()
    now[0] = 4.999
    errs = [a for a in sm.tick(now[0]) if isinstance(a, Error)]
    assert errs == []
    now[0] = 5.001
    errs = [a for a in sm.tick(now[0]) if isinstance(a, Error)]
    assert any(e.category == "timeout" and "BHM" in e.detail for e in errs)
    assert sm.state == ChargeState.ERROR
