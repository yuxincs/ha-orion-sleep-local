"""Independent freshness and occupancy tracking for the two sleep sensors."""

from dataclasses import dataclass

from .const import OCCUPANCY_DELAY, SENSOR_TIMEOUT, SIDES
from .protocol import OCCUPIED_CODES, Report, Sample, Status

IDLE_TIMEOUT = 10


@dataclass(frozen=True, slots=True)
class Reading:
    """A live sensor can still have an unknown status or missing vitals."""

    occupied: bool | None = None
    heart: int | None = None
    breathing: int | None = None


@dataclass(slots=True)
class _Tracker:
    sample: Sample | None = None
    last_report: float = 0
    last_tick: float = 0
    since: float | None = None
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
            self.since = None
            state = Reading(False) if report.status == 5 else Reading()
        else:
            if self.since is None:
                self.since = now
            state = self.reading or Reading()
            if state.occupied or (advanced and now - self.since >= OCCUPANCY_DELAY):
                state = Reading(True, report.heart, report.breathing)
        if previous is not None and (advanced or self.reading is not None):
            self.reading = state

    def reset(self) -> None:
        self.sample = self.since = self.reading = None
        self.idle = False


class SleepSensors:
    """Keep elapsed time local and never compare a sensor clock to wall time."""

    def __init__(self) -> None:
        self._sides = {side: _Tracker() for side in SIDES}

    @property
    def readings(self) -> dict[str, Reading | None]:
        return {side: tracker.reading for side, tracker in self._sides.items()}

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

    def update(self, status: Status, now: float) -> None:
        self.expire(now)
        established = [
            t for t in self._sides.values() if t.reading and t.reading.occupied
        ]
        for side, tracker in self._sides.items():
            tracker.update(status.zones[side].report, now)
        self.expire(now)

        # A second sensor can pick up the first person's pulse. Only suppress
        # an exact two-signal match against an already established side.
        # Simultaneous detections have no reliable tie-breaker.
        if len(established) == 1:
            source = established[0]
            other = next(t for t in self._sides.values() if t is not source)
            if (
                (a := source.reading)
                and a.occupied
                and a.heart is not None
                and a.breathing is not None
                and (b := other.sample)
                and (b.heart, b.breathing) == (a.heart, a.breathing)
            ):
                other.since = None
                if other.reading is not None:
                    other.reading = Reading()
