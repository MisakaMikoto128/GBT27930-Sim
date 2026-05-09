"""Abstract DC power supply + mock implementation for protocol-only debugging.

The real DC supply is not connected in the first project version. The mock
simulates a linear voltage ramp toward setpoint and reports the configured
current limit as 'measured current' under load (no load model).
"""
from abc import ABC, abstractmethod
import time
from typing import Callable


class PowerSupply(ABC):
    @abstractmethod
    def set_voltage(self, volts: float) -> None: ...
    @abstractmethod
    def set_current_limit(self, amps: float) -> None: ...
    @abstractmethod
    def output_on(self) -> None: ...
    @abstractmethod
    def output_off(self) -> None: ...
    @abstractmethod
    def read_voltage(self) -> float: ...
    @abstractmethod
    def read_current(self) -> float: ...
    @abstractmethod
    def is_output_on(self) -> bool: ...


class MockPowerSupply(PowerSupply):
    def __init__(self, ramp_v_per_s: float = 200.0,
                 clock: Callable[[], float] = time.monotonic):
        self._ramp = ramp_v_per_s
        self._clock = clock
        self._setpoint_v = 0.0
        self._current_limit_a = 0.0
        self._on = False
        self._actual_v = 0.0
        self._last_t = self._clock()

    def _advance(self) -> None:
        now = self._clock()
        dt = now - self._last_t
        self._last_t = now
        if not self._on:
            self._actual_v = 0.0
            return
        target = self._setpoint_v
        if self._actual_v < target:
            self._actual_v = min(target, self._actual_v + self._ramp * dt)
        elif self._actual_v > target:
            self._actual_v = max(target, self._actual_v - self._ramp * dt)

    def set_voltage(self, volts: float) -> None:
        self._advance()
        self._setpoint_v = float(volts)

    def set_current_limit(self, amps: float) -> None:
        self._current_limit_a = float(amps)

    def output_on(self) -> None:
        self._advance()
        self._on = True

    def output_off(self) -> None:
        self._advance()
        self._on = False
        self._actual_v = 0.0

    def read_voltage(self) -> float:
        self._advance()
        return round(self._actual_v, 2)

    def read_current(self) -> float:
        if not self._on:
            return 0.0
        return round(self._current_limit_a, 2)

    def is_output_on(self) -> bool:
        return self._on

    @property
    def ramp_v_per_s(self) -> float:
        """Configured linear ramp rate (V/s) for this mock supply."""
        return self._ramp
