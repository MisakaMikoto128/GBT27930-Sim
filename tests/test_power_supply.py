from charger.power_supply import MockPowerSupply, PowerSupply


def test_mock_initial_state():
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: 0.0)
    assert psu.read_voltage() == 0.0
    assert psu.read_current() == 0.0
    assert psu.is_output_on() is False


def test_mock_voltage_ramps_at_configured_rate():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=100.0, clock=lambda: now[0])
    psu.set_voltage(50.0)
    psu.set_current_limit(10.0)
    psu.output_on()
    now[0] = 0.25
    assert abs(psu.read_voltage() - 25.0) < 0.01
    now[0] = 0.5
    assert abs(psu.read_voltage() - 50.0) < 0.01
    now[0] = 1.0
    assert abs(psu.read_voltage() - 50.0) < 0.01    # clamped at setpoint


def test_mock_voltage_ramps_down_when_setpoint_decreases():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=100.0, clock=lambda: now[0])
    psu.set_voltage(100.0); psu.output_on()
    now[0] = 1.0
    assert abs(psu.read_voltage() - 100.0) < 0.01
    psu.set_voltage(80.0)
    now[0] = 1.1
    assert abs(psu.read_voltage() - 90.0) < 0.01
    now[0] = 1.2
    assert abs(psu.read_voltage() - 80.0) < 0.01


def test_mock_output_off_freezes_voltage_at_zero():
    now = [0.0]
    psu = MockPowerSupply(ramp_v_per_s=200.0, clock=lambda: now[0])
    psu.set_voltage(50.0); psu.output_on()
    now[0] = 0.5
    psu.output_off()
    now[0] = 1.0
    assert psu.read_voltage() == 0.0
    assert psu.is_output_on() is False


def test_mock_current_reports_at_current_limit_under_load():
    """Mock does not simulate a load; for first cut we just report the limit."""
    psu = MockPowerSupply(ramp_v_per_s=100.0, clock=lambda: 0.0)
    psu.set_current_limit(80.0)
    psu.output_on()
    assert psu.read_current() == 80.0


def test_powersupply_is_abstract():
    try:
        PowerSupply()
    except TypeError:
        return
    raise AssertionError("PowerSupply should not be instantiable")
