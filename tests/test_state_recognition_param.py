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


def test_entering_recognition_emits_crm_with_00_byte():
    """§11.1.3 — first CRM after BHM carries SPN2560=0x00 ('not yet
    recognised'). The byte switches to 0xAA only after BRM arrives."""
    sm, _ = _new_sm()
    sm.start()
    actions = sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sends = [a for a in actions if isinstance(a, SendFrame) and a.name == "CRM"]
    assert len(sends) == 1
    assert sends[0].payload[0] == 0x00


def test_crm_byte_switches_to_aa_after_brm_received():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))   # CRM(0x00)
    actions = sm.on_frame("BRM", _brm())                    # should flip to 0xAA
    # The BRM-receipt path doesn't itself emit CRM; the next tick does.
    now[0] = 0.001
    sends = [a for a in sm.tick(now[0])
             if isinstance(a, SendFrame) and a.name == "CRM"]
    assert len(sends) == 1
    assert sends[0].payload[0] == 0xAA


def test_chm_stops_after_handshake_per_spec_11_1_3():
    """§11.1.3 — CHM must stop once self-test passes (we model that as
    'BHM received' which triggers RECOGNITION entry)."""
    sm, now = _new_sm()
    sm.start()                                              # CHM emitted
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))    # enter RECOGNITION
    # Tick across 250 ms — CHM must NOT fire again, only CRM should.
    now[0] = 0.300
    sends = [a.name for a in sm.tick(now[0]) if isinstance(a, SendFrame)]
    assert "CHM" not in sends
    assert "CRM" in sends


def test_crm_emitted_periodically_at_250ms_after_handshake():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))    # initial CRM at t≈0
    now[0] = 0.249
    crm_pre = [a for a in sm.tick(now[0])
               if isinstance(a, SendFrame) and a.name == "CRM"]
    assert crm_pre == []
    now[0] = 0.251
    crm_post = [a for a in sm.tick(now[0])
                if isinstance(a, SendFrame) and a.name == "CRM"]
    assert len(crm_post) == 1


def test_recognition_timeout_5s_no_brm():
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    assert sm.state == ChargeState.RECOGNITION
    now[0] = 5.001
    actions = sm.tick(now[0])
    assert any(isinstance(a, Error) and "BRM" in a.detail for a in actions)
    assert sm.state == ChargeState.ERROR


def test_brm_received_advances_to_param_config_and_emits_cml_and_cts():
    """§11.2.3 — CML is sent immediately after BRM. CTS is also sent
    immediately (intentionally departing from §11.2.2's "after BCP" wording)
    because real BMSes routinely refuse to emit BCP until they have seen
    a CTS first — chicken-and-egg if we wait."""
    sm, _ = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    brm = _brm()
    actions = sm.on_frame("BRM", brm)
    assert sm.state == ChargeState.PARAM_CONFIG
    sent_names = _names(actions)
    assert "CML" in sent_names
    assert "CTS" in sent_names
    assert sm.session.brm is brm


def test_cml_emitted_periodically_at_500ms_in_param_config():
    """§11.2.3 — some BMSes only progress when CML keeps coming."""
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    sm.on_frame("BRM", _brm())                # initial CML at t≈0
    now[0] = 0.499
    cml_pre = [a for a in sm.tick(now[0])
               if isinstance(a, SendFrame) and a.name == "CML"]
    assert cml_pre == []
    now[0] = 0.501
    cml_post = [a for a in sm.tick(now[0])
                if isinstance(a, SendFrame) and a.name == "CML"]
    assert len(cml_post) == 1


def test_cml_max_voltage_clamped_to_bhm():
    """If BHM caps at 438 V, CML.max_voltage must not advertise 750 V."""
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: now[0])
    cfg = ChargerConfig()                     # default cml_max_voltage_v = 750
    sm = ChargeStateMachine(psu=psu, config=cfg, clock=lambda: now[0])
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=438.0))
    actions = sm.on_frame("BRM", _brm())
    cml_send = [a for a in actions if isinstance(a, SendFrame) and a.name == "CML"][0]
    # bytes 0-1 little-endian @ 0.1 V → 438.0 V raw = 4380 = 0x111C
    assert cml_send.payload[0] == 0x1C and cml_send.payload[1] == 0x11


def test_cts_emitted_periodically_at_500ms_in_param_config():
    """CTS starts on PARAM_CONFIG entry (alongside CML) and re-emits every
    500 ms until something else takes us out of the configuration phases."""
    sm, now = _new_sm()
    sm.start()
    sm.on_frame("BHM", BHM(max_battery_voltage_v=750.0))
    actions = sm.on_frame("BRM", _brm())     # initial CTS at t≈0
    initial_cts = [a for a in actions
                   if isinstance(a, SendFrame) and a.name == "CTS"]
    assert len(initial_cts) == 1
    now[0] = 0.499
    cts_pre = [a for a in sm.tick(now[0])
               if isinstance(a, SendFrame) and a.name == "CTS"]
    assert cts_pre == []
    now[0] = 0.501
    cts_post = [a for a in sm.tick(now[0])
                if isinstance(a, SendFrame) and a.name == "CTS"]
    assert len(cts_post) == 1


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
