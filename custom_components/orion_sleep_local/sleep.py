"""Track fresh sleep reports and filter cross-talk between the two sensors."""

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from .const import OCCUPANCY_DELAY, SENSOR_TIMEOUT, SIDES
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
        self.idle = False


@dataclass(frozen=True, slots=True)
class _Comparison:
    """Keep agreement flags, never a history of the rates themselves."""

    at: float
    close: bool
    separate: bool


@dataclass(slots=True)
class _Overlap:
    """Check a second arrival while the first side is still being confirmed."""

    first: _Tracker
    second: _Tracker
    started: float
    paired_at: float = float("-inf")
    pairs: deque[_Comparison] = field(
        default_factory=lambda: deque(maxlen=2 * ECHO_WINDOW)
    )

    def possible_echo(self, now: float) -> bool:
        """Only compare a pair when both clocks have advanced."""
        a, b = self.first.sample, self.second.sample
        if (
            a is None
            or b is None
            or self.first.arrival is None
            or self.second.arrival != self.started
        ):
            return False
        if min(self.first.last_tick, self.second.last_tick) > self.paired_at:
            self.paired_at = now
            self.compare(a, b, now)
        while self.pairs and now - self.pairs[0].at >= ECHO_WINDOW:
            self.pairs.popleft()

        # The sensor can report presence before it has usable rates. Give
        # borderline initial readings a few ticks, never an unlimited hold.
        age = now - self.started
        matches = sum(pair.close for pair in self.pairs)
        if not matches:
            return (
                age < SENSOR_TIMEOUT
                and len(self.pairs) < 3
                and not any(pair.separate for pair in self.pairs)
            )
        if age >= ACQUISITION_WINDOW and matches < 3:
            return False
        if age >= ECHO_WINDOW and matches * 10 < len(self.pairs):
            return False

        # Either signal can distinguish two people. A chance match must
        # not restart the entire separation period.
        if age >= SEPARATION_WINDOW:
            recent = [pair for pair in self.pairs if now - pair.at < SEPARATION_WINDOW]
            if len(recent) >= 3 and sum(pair.separate for pair in recent) >= 0.9 * len(
                recent
            ):
                return False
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

    @property
    def readings(self) -> dict[str, Reading | None]:
        return {side: tracker.reading for side, tracker in self._sides.items()}

    def presence(self, now: float) -> Presence:
        """One confirmed sleeper is enough. Absence needs two live clear pads."""
        state: Presence = "empty"
        for tracker in self._sides.values():
            reading = tracker.reading
            deadline = tracker.deadline
            if (
                deadline is None
                or now >= deadline
                or reading is None
                or reading.occupied is None
            ):
                state = "unknown"
            elif reading.occupied:
                return "occupied"
            elif tracker.since is not None and state == "empty":
                # The entity still says empty during the arrival debounce.
                state = "arriving"
        return state

    @property
    def deadline(self) -> float | None:
        return min(
            (d for t in self._sides.values() if (d := t.deadline) is not None),
            default=None,
        )

    def expire(self, now: float) -> None:
        for tracker in self._sides.values():
            if tracker.deadline is not None and now >= tracker.deadline:
                tracker.reset()
                self._overlap = None

    def update(self, status: Status, now: float) -> None:
        self.expire(now)
        established = [
            t for t in self._sides.values() if t.reading and t.reading.occupied
        ]
        for side, tracker in self._sides.items():
            tracker.update(status.zones[side].report, now)
        self.expire(now)

        # A single arrival can trigger both pads before either has rates.
        # Require two observed empty-to-occupied transitions in a known order.
        # Never choose a side from a tie, startup snapshots or power settings.
        left, right = self._sides.values()
        for first, second in ((left, right), (right, left)):
            if (
                second.arrival == now
                and first.arrival is not None
                and 0 < now - first.arrival <= OCCUPANCY_DELAY
            ):
                self._overlap = _Overlap(first, second, now)
        if self._overlap is not None:
            if self._overlap.possible_echo(now):
                if self._overlap.first.reading and self._overlap.first.reading.occupied:
                    self._overlap.second.withhold()
                return
            self._overlap = None

        # Outside the joint arrival window, retain the stricter exact-match
        # check against a single already established side.
        if len(established) == 1:
            source = established[0]
            other = right if source is left else left
            if (
                source.since is None
                or other.arrival is None
                or not 0 < other.arrival - source.since <= MAX_ECHO_ONSET
            ):
                return
            if (
                (a := source.reading)
                and a.occupied
                and a.heart is not None
                and a.breathing is not None
                and (b := other.sample)
                and (b.heart, b.breathing) == (a.heart, a.breathing)
            ):
                other.withhold()
