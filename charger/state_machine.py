"""Pure-python charge state machine.

Operates on Frame objects (already decoded) and emits Action objects.
The caller (worker) is responsible for serialising SendFrame.payload onto CAN
and for surfacing Error/StateChanged to the UI.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, List, Optional

from charger.protocol import Frame, CHM, CRM, CTS, CML, CRO, CCS, CST, CSD, BRM, BCP, BCL, BCS, BSD
from charger.power_supply import PowerSupply
from config_manager import ChargerConfig


# ---------------------------------------------------------------------------
# State and Mode enums
# ---------------------------------------------------------------------------

class ChargeState(Enum):
    IDLE         = auto()
    HANDSHAKE    = auto()
    RECOGNITION  = auto()
    PARAM_CONFIG = auto()
    PRECHARGE    = auto()
    READY        = auto()
    CHARGING     = auto()
    STOP         = auto()
    ERROR        = auto()


class Mode(Enum):
    AUTO   = auto()
    PAUSED = auto()


# ---------------------------------------------------------------------------
# Actions (returned to caller; SM never touches I/O directly)
# ---------------------------------------------------------------------------

@dataclass
class SendFrame:
    name: str
    dst: int
    payload: bytes


@dataclass
class StateChanged:
    src: ChargeState
    dst: ChargeState


@dataclass
class Error:
    category: str        # "timeout" | "safety" | "bms_abort" | "can"
    detail: str


@dataclass
class Info:
    detail: str


Action = object  # union of the above


# ---------------------------------------------------------------------------
# Session-scoped data captured from BMS frames
# ---------------------------------------------------------------------------

@dataclass
class SessionData:
    bms_max_voltage_v: Optional[float] = None         # from BHM
    brm: Optional[BRM] = None
    bcp: Optional[BCP] = None
    last_bcl: Optional[BCL] = None
    last_bcs: Optional[BCS] = None
    overcurrent_strikes: int = 0
    # BMS often sends BRO(0xAA) DURING our PRECHARGE (before we enter READY),
    # then stops BRO entirely once it sees our CRO(0xAA). Latch it so the
    # READY → CHARGING transition doesn't deadlock waiting for a fresh BRO.
    bro_aa_seen: bool = False


# ---------------------------------------------------------------------------
# Timeouts in seconds (per design doc §5.1)
# ---------------------------------------------------------------------------

TIMEOUT_HANDSHAKE_S    = 5.0
TIMEOUT_RECOGNITION_S  = 5.0
TIMEOUT_PARAM_CONFIG_S = 5.0
TIMEOUT_PRECHARGE_S    = 10.0
TIMEOUT_READY_S        = 5.0
# §11.3.1/§11.3.2 nominal cadence is 50 ms (BCL) / 250 ms (BCS); the spec's
# "1 s" for "loss of message" is the absolute floor. Real BMSes routinely have
# brief stalls (we observed a ~1 s BCS gap on a healthy session — see
# logs/frame_log_20260510_144927.txt). 2.5 s gives ten BCS slots / fifty BCL
# slots of headroom before we declare a watchdog kill.
TIMEOUT_CHARGING_BCL_S = 2.5
TIMEOUT_CHARGING_BCS_S = 2.5

CHM_PERIOD_S = 0.250
CRM_PERIOD_S = 0.250     # §11.1.3 — CRM every 250 ms once handshake done
CCS_PERIOD_S = 0.050
CML_PERIOD_S = 0.500
CTS_PERIOD_S = 0.500
CRO_PERIOD_S = 0.250
# §11.3.9 — CST every 10 ms while we're in STOP. BMS opens its main contactor
# only after seeing repeated CSTs; a single CST gets ignored as line noise.
CST_PERIOD_S = 0.010
# §11.4.2 — CSD every 250 ms once we have BSD from the BMS (charge-end stats).
CSD_PERIOD_S = 0.250
# After this long in STOP with everything quiet, auto-return to IDLE so the
# operator can start a fresh session without clicking Reset every time.
STOP_LINGER_S = 8.0

# Reason codes carried in CST.reason_bits when entering STOP.
# Placeholder values pending GB/T 27930-2015 Appendix verification.
STOP_REASON_BMS_REQUEST = 0x00       # BMS sent BST first — we acknowledge
STOP_REASON_OPERATOR    = 0x01       # operator pressed abort
STOP_REASON_SAFETY      = 0x02       # safety rule tripped (overcurrent, etc.)


class ChargeStateMachine:
    def __init__(self, psu: PowerSupply, config: ChargerConfig,
                 clock: Callable[[], float]):
        self._psu = psu
        self._cfg = config
        self._clock = clock

        self._state = ChargeState.IDLE
        self._state_entered_at = 0.0
        self._mode = Mode.AUTO
        self._pending_advance = False

        # periodic-frame schedulers (next-due time)
        self._next_chm_at = 0.0
        self._next_crm_at = float("inf")    # CRM scheduled when CHM stops
        self._next_ccs_at = 0.0
        self._next_cml_at = 0.0
        self._next_cts_at = 0.0
        self._next_cro_at = 0.0
        self._next_cst_at = float("inf")    # CST scheduled when STOP entered
        self._next_csd_at = float("inf")    # CSD scheduled once BSD seen
        self._stop_reason = STOP_REASON_OPERATOR
        self._charging_started_at = 0.0
        self._bsd_seen = False
        # CRM recognition byte — 0x00 before BRM received, 0xAA after.
        # §11.1.4: BMS stops BRM and advances only after seeing CRM(0xAA).
        self._crm_recognized = False

        # last-seen times for charging-phase watchdogs
        self._last_bcl_at = 0.0
        self._last_bcs_at = 0.0

        self._precharge_stable_since: Optional[float] = None

        # actions buffered by on_frame; flushed at start of next tick
        self._buffered_actions: List[Action] = []

        self.session = SessionData()

    # -- public API ---------------------------------------------------------

    @property
    def state(self) -> ChargeState:
        return self._state

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def pending_advance(self) -> bool:
        return self._pending_advance

    def start(self) -> List[Action]:
        """Begin or restart the GB/T 27930 handshake (250 ms CHM goes out).

        Allowed from IDLE (initial start), STOP (recharge after a completed
        session) and ERROR (recover without a separate Reset click). For
        non-trivial source states the PSU is forced off and the session
        record is cleared so the new handshake starts clean.
        """
        if self._state == ChargeState.HANDSHAKE:
            return []                       # already running, no-op
        if self._state != ChargeState.IDLE:
            self._psu.output_off()
            self.session = SessionData()
            self._pending_advance = False
        return self._enter(ChargeState.HANDSHAKE)

    def tick(self, now: float) -> List[Action]:
        actions: List[Action] = self._buffered_actions
        self._buffered_actions = []
        if self._state == ChargeState.HANDSHAKE:
            actions.extend(self._tick_handshake(now))
        elif self._state == ChargeState.RECOGNITION:
            # §11.1.3 — CHM has stopped; CRM goes out every 250 ms.
            actions.extend(self._tick_periodic_crm(now))
            if (now - self._state_entered_at) > TIMEOUT_RECOGNITION_S:
                actions.append(Error("timeout", "no BRM within 5s"))
                actions.extend(self._enter(ChargeState.ERROR))
        elif self._state == ChargeState.PARAM_CONFIG:
            actions.extend(self._tick_periodic_crm(now))
            actions.extend(self._tick_periodic_cml(now))
            actions.extend(self._tick_periodic_cts(now))
            if (now - self._state_entered_at) > TIMEOUT_PARAM_CONFIG_S:
                actions.append(Error("timeout", "no BCP within 5s"))
                actions.extend(self._enter(ChargeState.ERROR))
        elif self._state == ChargeState.PRECHARGE:
            actions.extend(self._tick_periodic_crm(now))
            actions.extend(self._tick_periodic_cml(now))
            actions.extend(self._tick_periodic_cts(now))
            actions.extend(self._tick_precharge(now))
        elif self._state == ChargeState.READY:
            actions.extend(self._tick_periodic_crm(now))
            actions.extend(self._tick_periodic_cml(now))
            actions.extend(self._tick_periodic_cts(now))
            actions.extend(self._tick_periodic_cro(now))
            if (now - self._state_entered_at) > TIMEOUT_READY_S:
                actions.append(Error("timeout", "no BRO within 5s"))
                actions.extend(self._enter(ChargeState.ERROR))
        elif self._state == ChargeState.CHARGING:
            actions.extend(self._tick_periodic_crm(now))
            actions.extend(self._tick_periodic_cml(now))
            actions.extend(self._tick_periodic_cts(now))
            actions.extend(self._tick_charging(now))
        elif self._state == ChargeState.STOP:
            actions.extend(self._tick_stop(now))
        return actions

    def on_frame(self, name: str, frame: Frame) -> List[Action]:
        if name == "BST":
            # If we're already in STOP (we initiated abort), BST means the BMS
            # has acknowledged us — keep blasting CST so it has the confidence
            # to open the contactor, no need to re-enter STOP.
            if self._state == ChargeState.STOP:
                return []
            if self._state in (ChargeState.IDLE, ChargeState.ERROR):
                return []
            self._psu.output_off()
            return self._enter(ChargeState.STOP, stop_reason=STOP_REASON_BMS_REQUEST)

        if name == "BSD" and self._state == ChargeState.STOP:
            # §11.4.1 — BSD arriving means BMS is into the charge-end phase, so
            # the contactor is open. Start CSD 250 ms periodic in response.
            if not self._bsd_seen:
                self._bsd_seen = True
                self._next_csd_at = self._clock()
            return []

        if self._state == ChargeState.HANDSHAKE and name == "BHM":
            self.session.bms_max_voltage_v = float(frame.max_battery_voltage_v)
            return self._maybe_advance(ChargeState.RECOGNITION)
        if self._state == ChargeState.RECOGNITION and name == "BRM":
            self.session.brm = frame
            # §11.1.3 / §11.1.4 — flip recognition byte to 0xAA so the BMS
            # knows we've completed identification and stops sending BRM.
            self._crm_recognized = True
            self._next_crm_at = self._clock()    # send 0xAA-CRM next tick
            return self._maybe_advance(ChargeState.PARAM_CONFIG)
        if self._state == ChargeState.PARAM_CONFIG and name == "BCP":
            self.session.bcp = frame
            # CTS only starts going out *after* we've seen BCP — §11.2.2.
            # Schedule the first one for the next tick so it goes alongside
            # the next CML emission instead of in the middle of a frame.
            self._next_cts_at = self._clock()
            return self._maybe_advance(ChargeState.PRECHARGE)
        # Latch BRO(0xAA) regardless of state — BMS may send it during our
        # PRECHARGE and then stop once CRO is on the wire.
        if name == "BRO" and frame.ready == 0xAA:
            self.session.bro_aa_seen = True
            if self._state == ChargeState.READY:
                return self._maybe_advance(ChargeState.CHARGING)

        # If BMS starts sending BCL while we're still in READY, the BMS has
        # already closed its main contactor and considers us in charging
        # phase — follow it (defensive against a missed BRO transition).
        if self._state == ChargeState.READY and name == "BCL":
            advance_actions = self._maybe_advance(ChargeState.CHARGING)
            # Process the BCL itself in CHARGING by re-feeding it.
            if self._state == ChargeState.CHARGING:
                follow_up = self.on_frame("BCL", frame)
                advance_actions = list(advance_actions) + list(follow_up)
            return advance_actions

        if self._state == ChargeState.CHARGING and name == "BCL":
            self.session.last_bcl = frame
            self._last_bcl_at = self._clock()
            # Clamp to CML window — never let BMS demands push the PSU outside
            # what we advertised in CML. Real hardware would refuse anyway;
            # clamping here makes the behaviour explicit and the log honest.
            v = max(self._cfg.cml_min_voltage_v,
                    min(frame.voltage_demand_v, self._cfg.cml_max_voltage_v))
            i = max(self._cfg.cml_min_current_a,
                    min(frame.current_demand_a, self._cfg.cml_max_current_a))
            self._psu.set_voltage(v)
            self._psu.set_current_limit(i)
            return []

        if self._state == ChargeState.CHARGING and name == "BCS":
            self.session.last_bcs = frame
            self._last_bcs_at = self._clock()
            overcurrent_actions = self._check_overcurrent(frame)
            self._buffered_actions.extend(overcurrent_actions)
            return []

        return []

    # -- private ------------------------------------------------------------

    def _enter(self, new_state: ChargeState,
               *, stop_reason: int = STOP_REASON_OPERATOR) -> List[Action]:
        old = self._state
        self._state = new_state
        self._state_entered_at = self._clock()
        self._pending_advance = False
        out: List[Action] = [StateChanged(old, new_state)]

        if new_state == ChargeState.HANDSHAKE:
            self._next_chm_at = self._clock()
            out.extend(self._emit_chm_now())

        elif new_state == ChargeState.RECOGNITION:
            # §11.1.3 — STOP CHM (the standard explicitly says CHM ends when
            # CRM begins) and START CRM at 250 ms periodic. Initial value is
            # 0x00 ("not yet recognised"); switches to 0xAA when BRM arrives
            # via on_frame.  §11.1.4: BMS will only stop BRM and advance to
            # parameter config after seeing CRM(0xAA).
            self._next_chm_at = float("inf")
            self._crm_recognized = False
            self._next_crm_at = self._clock()
            out.extend(self._emit_crm_now())

        elif new_state == ChargeState.PARAM_CONFIG:
            # Send CML immediately and start the 500 ms periodic emission.
            # Per §11.2.3 some BMSes only progress to BCP once they see CML
            # arriving repeatedly — a single CML is not enough.
            self._next_cml_at = self._clock()
            out.extend(self._emit_cml_now())
            # CTS: §11.2.2 *says* "after receiving BCP" but real-world BMSes
            # frequently invert this — they will not send BCP until they have
            # received at least one CTS. To avoid that chicken-and-egg
            # deadlock we start CTS immediately on PARAM_CONFIG entry,
            # continuing the 500 ms cadence the spec requires for CTS once
            # it begins. (Spec violation by-the-letter, but matches what
            # GB/T 27930 BMS implementations actually do in practice.)
            self._next_cts_at = self._clock()
            out.extend(self._emit_cts_now())

        elif new_state == ChargeState.PRECHARGE:
            target = self.session.bcp.current_battery_voltage_v
            self._psu.set_voltage(target)
            self._psu.set_current_limit(self._cfg.precharge_current_limit_a)
            self._psu.output_on()
            tol = self._cfg.precharge_tolerance_v
            if hasattr(self._psu, 'ramp_v_per_s'):
                entry_v = max(0.0, target - tol)
                self._precharge_stable_since = (
                    self._state_entered_at + entry_v / self._psu.ramp_v_per_s
                )
            else:
                self._precharge_stable_since = None
            # CRO does not start firing until READY.
            self._next_cro_at = float("inf")

        elif new_state == ChargeState.READY:
            # Send CRO once immediately, then keep emitting every 250 ms
            # per §11.2.5 until BMS responds with BRO(0xAA).
            self._next_cro_at = self._clock()
            out.extend(self._emit_cro_now())
            # If BMS already sent BRO(0xAA) during our PRECHARGE, advance
            # straight to CHARGING — BMS won't repeat BRO once it sees CRO.
            if self.session.bro_aa_seen and self._mode == Mode.AUTO:
                out.extend(self._enter(ChargeState.CHARGING))

        elif new_state == ChargeState.CHARGING:
            self._next_ccs_at = self._clock()
            self._last_bcl_at = self._clock()
            self._last_bcs_at = self._clock()
            self._charging_started_at = self._clock()

        elif new_state == ChargeState.STOP:
            # §11.3.9 — start emitting CST every 10 ms RIGHT NOW. BMS opens its
            # main contactor only after seeing several CSTs in a row; sending
            # one frame and going silent leaves the contactor closed.
            self._psu.output_off()
            self._stop_reason = stop_reason
            self._next_cst_at = self._clock()
            self._next_csd_at = float("inf")        # CSD waits for first BSD
            self._bsd_seen = False
            out.extend(self._emit_cst_now())

        elif new_state == ChargeState.ERROR:
            self._psu.output_off()

        return out

    def _tick_periodic_chm(self, now: float) -> List[Action]:
        if now >= self._next_chm_at:
            return self._emit_chm_now()
        return []

    def _emit_chm_now(self) -> List[Action]:
        # §11.1.1 表 8 — V1.1 is fixed by the standard:
        # byte1=0x01, byte2=0x01, byte3=0x00. The charger always advertises
        # V1.1 regardless of what the BMS replies in BRM.
        chm = CHM(version_lo=1, version_mid=1, version_hi=0)
        self._next_chm_at = self._clock() + CHM_PERIOD_S
        return [SendFrame("CHM", self._cfg.bms_addr, chm.to_bytes())]

    def _tick_periodic_crm(self, now: float) -> List[Action]:
        if now >= self._next_crm_at:
            return self._emit_crm_now()
        return []

    def _emit_crm_now(self) -> List[Action]:
        # §11.1.3 — recognition byte:
        #   0x00 before BMS recognition complete (i.e. before BRM received)
        #   0xAA after BRM received (tells BMS to stop BRM, send BCP).
        # charger_sn_lo is 必须项; region_code is 可选项 → all-FF per §8.7.
        recognition_byte = 0xAA if self._crm_recognized else 0x00
        crm = CRM(recognition=recognition_byte,
                  charger_sn_lo=1, region_code=0xFFFFFF)
        self._next_crm_at = self._clock() + CRM_PERIOD_S
        return [SendFrame("CRM", self._cfg.bms_addr, crm.to_bytes())]

    def _tick_periodic_cml(self, now: float) -> List[Action]:
        if now >= self._next_cml_at:
            return self._emit_cml_now()
        return []

    def _emit_cml_now(self) -> List[Action]:
        # Clamp the upper voltage we advertise to whatever BHM said the
        # battery can take — some BMSes treat CML.max_voltage > BHM.max
        # as a parameter mismatch and refuse to advance to BCP.
        max_v = self._cfg.cml_max_voltage_v
        if self.session.bms_max_voltage_v is not None:
            max_v = min(max_v, self.session.bms_max_voltage_v)
        cml = CML(max_voltage_v=max_v,
                  min_voltage_v=self._cfg.cml_min_voltage_v,
                  max_current_a=self._cfg.cml_max_current_a,
                  min_current_a=self._cfg.cml_min_current_a)
        self._next_cml_at = self._clock() + CML_PERIOD_S
        return [SendFrame("CML", self._cfg.bms_addr, cml.to_bytes())]

    def _tick_periodic_cts(self, now: float) -> List[Action]:
        if now >= self._next_cts_at:
            return self._emit_cts_now()
        return []

    def _emit_cts_now(self) -> List[Action]:
        from datetime import datetime
        t = datetime.now()
        cts = CTS(year=t.year, month=t.month, day=t.day,
                  hour=t.hour, minute=t.minute, second=t.second)
        self._next_cts_at = self._clock() + CTS_PERIOD_S
        return [SendFrame("CTS", self._cfg.bms_addr, cts.to_bytes())]

    def _tick_periodic_cro(self, now: float) -> List[Action]:
        if now >= self._next_cro_at:
            return self._emit_cro_now()
        return []

    def _emit_cro_now(self) -> List[Action]:
        cro = CRO(ready=0xAA)
        self._next_cro_at = self._clock() + CRO_PERIOD_S
        return [SendFrame("CRO", self._cfg.bms_addr, cro.to_bytes())]

    def _emit_cst_now(self) -> List[Action]:
        cst = CST(reason_bits=self._stop_reason, fault_bits=0, error_bits=0)
        self._next_cst_at = self._clock() + CST_PERIOD_S
        return [SendFrame("CST", self._cfg.bms_addr, cst.to_bytes())]

    def _emit_csd_now(self) -> List[Action]:
        # Charge time in minutes since CHARGING entry. Mock PSU has no real
        # energy accumulator, so output_energy_kwh is left at 0.
        elapsed_min = 0
        if self._charging_started_at > 0:
            elapsed_min = int((self._clock() - self._charging_started_at) // 60)
        csd = CSD(charge_time_min=elapsed_min,
                  output_energy_kwh=0.0,
                  charger_sn=self._cfg.src_addr)
        self._next_csd_at = self._clock() + CSD_PERIOD_S
        return [SendFrame("CSD", self._cfg.bms_addr, csd.to_bytes())]

    def _tick_stop(self, now: float) -> List[Action]:
        out: List[Action] = []
        # Keep CST flowing at 10 ms cadence — that's what convinces the BMS
        # to actually open its main contactor (single CST gets ignored).
        if now >= self._next_cst_at:
            out.extend(self._emit_cst_now())
        if now >= self._next_csd_at:
            out.extend(self._emit_csd_now())
        # After a quiet linger, fall back to IDLE so the operator can start a
        # new session without manual reset.
        if (now - self._state_entered_at) > STOP_LINGER_S:
            out.append(StateChanged(ChargeState.STOP, ChargeState.IDLE))
            self._state = ChargeState.IDLE
            self._state_entered_at = now
            self._next_cst_at = float("inf")
            self._next_csd_at = float("inf")
            self.session = SessionData()
        return out

    def _tick_precharge(self, now: float) -> List[Action]:
        out: List[Action] = []
        target = self.session.bcp.current_battery_voltage_v
        actual = self._psu.read_voltage()
        diff = abs(actual - target)
        tol = self._cfg.precharge_tolerance_v
        if diff <= tol:
            if self._precharge_stable_since is None:
                self._precharge_stable_since = now
            stable_duration = now - self._precharge_stable_since
            if stable_duration >= self._cfg.precharge_stable_ms / 1000.0:
                if self._mode == Mode.AUTO:
                    out.extend(self._enter(ChargeState.READY))
                else:
                    self._pending_advance = True
                return out
        else:
            self._precharge_stable_since = None
        # timeout check
        if (now - self._state_entered_at) > TIMEOUT_PRECHARGE_S:
            if diff > tol:
                out.append(Error("safety",
                    f"precharge unstable: |{actual:.1f}-{target:.1f}|>{tol:.0f}V"))
            else:
                out.append(Error("timeout", "precharge stability not reached"))
            out.extend(self._enter(ChargeState.ERROR))
        return out

    def _tick_charging(self, now: float) -> List[Action]:
        out: List[Action] = []
        # 50ms CCS
        if now >= self._next_ccs_at:
            actual_v = self._psu.read_voltage()
            actual_i = self._psu.read_current()
            elapsed_min = int((now - self._state_entered_at) // 60)
            # SPN3929 (§11.3.3): bits 0-1 = 00 (charging allowed), bits 2-3 = 00
            # (no pause request); upper 6 unused bits = 1 per §8.7 ⇒ 0xFC.
            ccs = CCS(voltage_v=actual_v, current_a=actual_i,
                      charge_time_min=elapsed_min,
                      charge_allow_bits=0xFC)
            out.append(SendFrame("CCS", self._cfg.bms_addr, ccs.to_bytes()))
            self._next_ccs_at = now + CCS_PERIOD_S
        # watchdogs — collect all violations, enter ERROR once.
        # A tiny epsilon (0.5 ms) is added to avoid false triggers caused by
        # floating-point accumulation when the caller advances time in small
        # increments (e.g. 50 ms × 20 = 1.000…09 s instead of exactly 1.0 s).
        _WATCHDOG_EPS = 5e-4
        timed_out = False
        if (now - self._last_bcs_at) > TIMEOUT_CHARGING_BCS_S + _WATCHDOG_EPS:
            out.append(Error("timeout", "no BCS for >1s"))
            timed_out = True
        if (now - self._last_bcl_at) > TIMEOUT_CHARGING_BCL_S + _WATCHDOG_EPS:
            out.append(Error("timeout", "no BCL for >1s"))
            timed_out = True
        if timed_out:
            out.extend(self._enter(ChargeState.ERROR))
            return out
        return out

    def _check_overcurrent(self, bcs) -> List[Action]:
        bcl = self.session.last_bcl
        if bcl is None or bcl.current_demand_a <= 0:
            return []
        threshold = 1.1 * bcl.current_demand_a
        if bcs.current_a > threshold:
            self.session.overcurrent_strikes += 1
        else:
            self.session.overcurrent_strikes = 0
        if self.session.overcurrent_strikes >= 3:
            out = [Error("safety",
                f"overcurrent: {bcs.current_a:.1f}A > "
                f"110%×{bcl.current_demand_a:.1f}A for 3 BCS in a row")]
            out.extend(self._enter(ChargeState.STOP, stop_reason=STOP_REASON_SAFETY))
            return out
        return []

    def _tick_handshake(self, now: float) -> List[Action]:
        out: List[Action] = []
        if now >= self._next_chm_at:
            out.extend(self._emit_chm_now())
        if (now - self._state_entered_at) > TIMEOUT_HANDSHAKE_S:
            out.append(Error("timeout", "no BHM within 5s"))
            out.extend(self._enter(ChargeState.ERROR))
        return out

    def _maybe_advance(self, target: ChargeState) -> List[Action]:
        if self._mode == Mode.PAUSED:
            self._pending_advance = True
            return []
        return self._enter(target)

    def _next_auto_state(self) -> Optional[ChargeState]:
        seq = {
            ChargeState.HANDSHAKE:    ChargeState.RECOGNITION,
            ChargeState.RECOGNITION:  ChargeState.PARAM_CONFIG,
            ChargeState.PARAM_CONFIG: ChargeState.PRECHARGE,
            ChargeState.PRECHARGE:    ChargeState.READY,
            ChargeState.READY:        ChargeState.CHARGING,
        }
        return seq.get(self._state)

    # -- operator API ---------------------------------------------------------

    def pause(self) -> None:
        self._mode = Mode.PAUSED

    def resume(self) -> None:
        self._mode = Mode.AUTO

    def step(self) -> List[Action]:
        """Advance one state if pending_advance is set."""
        if self._mode != Mode.PAUSED or not self._pending_advance:
            return []
        target = self._next_auto_state()
        if target is None:
            return []
        return self._enter(target)

    def skip(self) -> List[Action]:
        """Force-advance regardless of pending_advance.
        CHARGING is never skippable."""
        if self._mode != Mode.PAUSED:
            return []
        if self._state == ChargeState.CHARGING:
            return []
        target = self._next_auto_state()
        if target is None:
            return []
        return self._enter(target)

    def abort(self) -> List[Action]:
        if self._state in (ChargeState.IDLE, ChargeState.STOP, ChargeState.ERROR):
            return []
        return self._enter(ChargeState.STOP)

    def reset(self) -> List[Action]:
        if self._state != ChargeState.ERROR:
            return []
        old = self._state
        self._state = ChargeState.IDLE
        self.session = SessionData()
        self._pending_advance = False
        return [StateChanged(old, ChargeState.IDLE)]
