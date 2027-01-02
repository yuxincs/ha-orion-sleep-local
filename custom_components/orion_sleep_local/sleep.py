"""Track fresh sleep reports and filter cross-talk between the two sensors."""

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from .const import OCCUPANCY_DELAY, RECONNECT_WINDOW, SENSOR_TIMEOUT, SIDES
from .protocol import OCCUPIED_CODES, Report, Sample, Status

IDLE_TIMEOUT = 10
# Local heuristics. Every duration uses monotonic seconds.
ACQUISITION_WINDOW = 90
ECHO_WINDOW = 180
SEPARATION_WINDOW = 60
MAX_ECHO_ONSET = 120
type Presence = Literal["empty", "arriving", "occupied", "unknown"]


@dataclass(frozen=True, slots=True)
class Reading:
    """A live sensor can still have an unknown status or missing vitals."""

    occupied: bool | None = None
    heart: int | None = None
    breathing: int | None = None
    possible_echo: bool = False


@dataclass(slots=True)
class _Tracker:
    sample: Sample | None = None
    last_report: float = 0
    last_tick: float = 0
    since: float | None = None
    arrival: float | None = None
    started_without_rates: bool = False
    reading: Reading | None = None
    idle: bool = False

    @property
    def deadline(self) -> float | None:
        if self.sample is None:
            return None
        expires = self.last_tick + SENSOR_TIMEOUT
        return min(expires, self.last_report + IDLE_TIMEOUT) if self.idle else expires

    def update(self, report: Report, now: float) -> None:
        if report == "idle":
            self.idle = True
            return
        if report is None:
            self.reset()
            return

        self.last_report = now
        self.idle = False
        previous = self.sample
        advanced = previous is None or report.clock != previous.clock
        self.sample = report
        if advanced:
            self.last_tick = now

        # Require both elapsed time and advancing timestamps. A repeated
        # report can clear detection but can never finish confirming it.
        if report.status not in OCCUPIED_CODES:
            self.since = self.arrival = None
            self.started_without_rates = False
            state = Reading(False) if report.status == 5 else Reading()
        else:
            if (
                advanced
                and previous is not None
                and previous.status == 5
                and self.reading is not None
                and self.reading.occupied is False
            ):
                self.arrival = now
                self.started_without_rates = (
                    report.heart is None and report.breathing is None
                )
            if self.since is None:
                self.since = now
            state = self.reading or Reading()
            if state.occupied or (advanced and now - self.since >= OCCUPANCY_DELAY):
                state = Reading(True, report.heart, report.breathing)
        if previous is not None and (advanced or self.reading is not None):
            self.reading = state

    def withhold(self) -> None:
        """An ambiguous signal proves neither occupancy nor absence."""
        self.since = None
        if self.reading is not None:
            self.reading = Reading(possible_echo=True)

    def reset(self) -> None:
        self.sample = self.since = self.arrival = self.reading = None
        self.started_without_rates = False
        self.idle = False


@dataclass(frozen=True, slots=True)
class _Comparison:
    """Keep agreement flags, never a history of the rates themselves."""

    at: float
    close: bool
    separate: bool


@dataclass(slots=True)
class _Overlap:
    """Compare an ordered pair of arrivals, even during noisy acquisition."""

    first: _Tracker
    second: _Tracker
    started: float
    resuming: bool = False
    echo: bool = field(default=True, init=False)
    paired_at: float = float("-inf")
    pairs: deque[_Comparison] = field(
        default_factory=lambda: deque(maxlen=2 * ECHO_WINDOW)
    )

    def update(self, now: float) -> bool:
        """Return whether to keep comparing. Only sample two advancing clocks."""
        a, b = self.first.sample, self.second.sample
        if (
            a is None
            or b is None
            or a.status not in OCCUPIED_CODES
            or b.status not in OCCUPIED_CODES
        ):
            return False
        if min(self.first.last_tick, self.second.last_tick) > self.paired_at:
            self.paired_at = now
            self.compare(a, b, now)
        while self.pairs and now - self.pairs[0].at >= ECHO_WINDOW:
            self.pairs.popleft()

        age = now - self.started
        # Either signal can distinguish two people. A chance match must
        # not restart the entire separation period.
        if age >= SEPARATION_WINDOW:
            recent = [pair for pair in self.pairs if now - pair.at < SEPARATION_WINDOW]
            if len(recent) >= 3 and sum(pair.separate for pair in recent) >= 0.9 * len(
                recent
            ):
                return False

        # A bad first estimate allows both sides to confirm. Look for sustained
        # agreement during acquisition, or for a full window when the pair was
        # already tracking together before a brief interruption.
        if not self.echo:
            if age >= (ECHO_WINDOW if self.resuming else ACQUISITION_WINDOW):
                return False
            recent = [pair for pair in self.pairs if now - pair.at < 30]
            self.echo = (
                len(recent) >= 12
                and recent[-1].at - recent[0].at >= 10
                and sum(pair.close for pair in recent) >= 0.8 * len(recent)
            )
            return True

        matches = sum(pair.close for pair in self.pairs)
        if age >= ACQUISITION_WINDOW and matches < 3:
            return False
        if age >= ECHO_WINDOW and matches * 10 < len(self.pairs):
            return False
        if not matches:
            self.echo = (
                age < SENSOR_TIMEOUT
                and len(self.pairs) < 3
                and not any(pair.separate for pair in self.pairs)
            )
        return True

    def compare(self, a: Sample, b: Sample, now: float) -> None:
        if (
            a.heart is None
            or b.heart is None
            or a.breathing is None
            or b.breathing is None
        ):
            return

        heart = abs(a.heart - b.heart)
        breathing = abs(a.breathing - b.breathing)
        self.pairs.append(
            _Comparison(
                now,
                close=heart <= 4 and breathing <= 3,
                separate=heart > 10 or breathing > 4,
            )
        )


class SleepSensors:
    """Keep elapsed time local and never compare a sensor clock to wall time."""

    def __init__(self) -> None:
        self._sides = {side: _Tracker() for side in SIDES}
        self._overlap: _Overlap | None = None
        self._prior_order: tuple[_Tracker, _Tracker, float] | None = None

    @property
    def readings(self) -> dict[str, Reading | None]:
        return {side: tracker.reading for side, tracker in self._sides.items()}

    def side_presence(self, side: str, now: float) -> Presence:
        """Distinguish a live, unconfirmed return from a missing signal."""
        tracker = self._sides[side]
        reading = tracker.reading
        deadline = tracker.deadline
        if deadline is None or now >= deadline or reading is None:
            return "unknown"
        if reading.occupied is None:
            # A second sleeper can emerge from overlap without another clear
            # sample. Preserve a live arrival, never infer one on reconnect.
            if reading.possible_echo and tracker.arrival is not None:
                return "arriving"
            return "unknown"
        if reading.occupied:
            return "occupied"
        # The entity still says empty during the arrival debounce.
        return "arriving" if tracker.since is not None else "empty"

    def presence(self, now: float) -> Presence:
        """One confirmed sleeper is enough. Absence needs two live clear pads."""
        states = {self.side_presence(side, now) for side in SIDES}
        if "occupied" in states:
            return "occupied"
        if "unknown" in states:
            return "unknown"
        return "arriving" if "arriving" in states else "empty"

    @property
    def deadline(self) -> float | None:
        return min(
            (d for t in self._sides.values() if (d := t.deadline) is not None),
            default=None,
        )

    def _interrupt_overlap(self) -> None:
        """Keep only the order of a corroborated echo across a short gap."""
        overlap, self._overlap = self._overlap, None
        if overlap and overlap.echo and sum(p.close for p in overlap.pairs) >= 3:
            last = min(overlap.first.last_tick, overlap.second.last_tick)
            self._prior_order = overlap.first, overlap.second, last + RECONNECT_WINDOW

    def disconnect(self) -> None:
        """Drop every reading and require new sensor clocks after a disconnect."""
        self._interrupt_overlap()
        for tracker in self._sides.values():
            tracker.reset()

    def expire(self, now: float) -> None:
        for tracker in self._sides.values():
            if tracker.deadline is not None and now >= tracker.deadline:
                self._interrupt_overlap()
                tracker.reset()

    def _resume_overlap(self, now: float) -> None:
        """An idle packet may precede the first real pair on reconnect."""
        if self._prior_order is None:
            return
        first, second, until = self._prior_order
        self._prior_order = None
        if now >= until:
            return
        for tracker in (first, second):
            if tracker.since is None:
                if not tracker.idle:
                    return  # Clear, invalid or missing.
            elif now - tracker.since > OCCUPANCY_DELAY:
                return  # One side returned by itself.
        if first.since is None or second.since is None:
            self._prior_order = first, second, until
            return
        # The returning snapshot is a baseline, never evidence of agreement.
        self._overlap = _Overlap(first, second, now, resuming=True, paired_at=now)

    def update(self, status: Status, now: float) -> None:
        self.expire(now)
        established = [
            t for t in self._sides.values() if t.reading and t.reading.occupied
        ]
        for side, tracker in self._sides.items():
            tracker.update(status.zones[side].report, now)
        self.expire(now)
        self._resume_overlap(now)

        # A single sleeper can trigger the other pad well after the first
        # side confirms. Require two live transitions in a known order.
        left, right = self._sides.values()
        for first, second in ((left, right), (right, left)):
            if second.arrival != now:
                continue
            if (
                first.reading
                and first.reading.possible_echo
                and first.since is not None
                and now - first.since < OCCUPANCY_DELAY
            ):
                # The original sleeper returned before the echo could confirm
                # on its own. Don't turn that brief clear into a side change.
                self._overlap = _Overlap(second, first, now)
                first.withhold()
            elif (
                first.arrival is not None and 0 < now - first.arrival <= MAX_ECHO_ONSET
            ):
                self._overlap = _Overlap(first, second, now)
        if self._overlap is not None:
            if self._overlap.update(now):
                first_reading = self._overlap.first.reading
                if self._overlap.echo and first_reading and first_reading.occupied:
                    self._overlap.second.withhold()
                return
            self._overlap = None

        # A new signal much later in the night may be a brief pulse with no
        # rates. Give it time to settle without delaying the first sleeper.
        if len(established) == 1:
            source = established[0]
            other = right if source is left else left
            if (
                source.since is None
                or other.arrival is None
                or other.arrival <= source.since
                or (a := source.reading) is None
                or not a.occupied
                or (b := other.sample) is None
            ):
                return
            if other.started_without_rates and now - other.arrival < SENSOR_TIMEOUT:
                other.withhold()
            # If we joined mid-session, we only know the first pad was
            # already occupied. Require an exact copy to extend the hold.
            elif (
                source.arrival is None
                and other.arrival - source.since <= MAX_ECHO_ONSET
                and a.heart is not None
                and a.breathing is not None
                and (b.heart, b.breathing) == (a.heart, a.breathing)
            ):
                other.withhold()
