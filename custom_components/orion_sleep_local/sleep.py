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
SETTLING_WINDOW = 20
MIN_PAIRS = 12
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
    secondary: bool = False
    reading: Reading | None = None
    idle: bool = False

    @property
    def active(self) -> bool:
        """The raw signal survives withholding and interleaved idle packets."""
        return self.sample is not None and self.sample.status in OCCUPIED_CODES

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
            self.secondary = False
            state = Reading(False) if report.status == 5 else Reading()
        else:
            if (
                previous is not None
                and previous.status == 5
                and self.reading is not None
                and self.reading.occupied is False
            ):
                # Status can change between clock ticks. Preserve the edge,
                # but require an advancing clock to confirm it below.
                self.arrival = now
            if self.since is None:
                self.since = now
            state = self.reading or Reading()
            if state.occupied or (advanced and now - self.since >= OCCUPANCY_DELAY):
                state = Reading(True, report.heart, report.breathing)
                self.secondary = False
        if previous is not None and (advanced or self.reading is not None):
            self.reading = state

    def withhold(self, *, secondary: bool = True) -> None:
        """An ambiguous signal proves neither occupancy nor absence."""
        self.since = None
        self.secondary = secondary
        if self.reading is not None:
            self.reading = Reading(possible_echo=True)

    def reset(self) -> None:
        self.sample = self.since = self.arrival = self.reading = None
        self.secondary = False
        self.idle = False


@dataclass(frozen=True, slots=True)
class _Comparison:
    """Keep agreement flags, never a history of the rates themselves."""

    at: float
    close: bool
    separate: bool


@dataclass(slots=True)
class _Overlap:
    """Compare two active pads. Without an established order, neither wins."""

    first: _Tracker
    second: _Tracker
    started: float
    ordered: bool = True
    resuming: bool = False
    echo: bool = field(default=True, init=False)
    settled: bool = field(default=False, init=False)
    paired_at: float = float("-inf")
    pairs: deque[_Comparison] = field(
        default_factory=lambda: deque(maxlen=2 * ECHO_WINDOW)
    )

    def update(self, now: float) -> bool:
        """Return whether to keep comparing. Only sample two advancing clocks."""
        if min(self.first.last_tick, self.second.last_tick) > self.paired_at:
            self.paired_at = now
            a, b = self.first.sample, self.second.sample
            assert a is not None and b is not None
            self.compare(a, b, now)
        while self.pairs and now - self.pairs[0].at >= ECHO_WINDOW:
            self.pairs.popleft()

        age = now - self.started
        if not self.settled:
            # Only a live arrival with clearly distinct readings throughout
            # confirmation can start both zones immediately. On a cold start
            # the broker's first pair of readings has no arrival history.
            self.settled = age >= OCCUPANCY_DELAY
            live = self.first.arrival is not None and self.second.arrival is not None
            self.echo = not (
                (self.ordered or live)
                and self.pairs
                and (not self.settled or len(self.pairs) >= 2)
                and all(pair.separate for pair in self.pairs)
            )
            return True

        if self.echo and (not self.pairs or now - self.pairs[-1].at >= SENSOR_TIMEOUT):
            return True
        matches = sum(pair.close for pair in self.pairs)
        if self._separated(now, age, matches):
            return False
        if self.echo:
            return self._still_ambiguous(age, matches)

        # A bad first estimate can let both sides confirm. Keep checking for
        # agreement during acquisition before accepting them as independent.
        if age >= (ECHO_WINDOW if self.resuming else ACQUISITION_WINDOW):
            return False
        recent = [pair for pair in self.pairs if now - pair.at < 30]
        self.echo = (
            len(recent) >= MIN_PAIRS
            and recent[-1].at - recent[0].at >= 10
            and sum(pair.close for pair in recent) >= 0.8 * len(recent)
        )
        return True

    def _separated(self, now: float, age: float, matches: int) -> bool:
        """Require sustained differences, especially after prior agreement."""
        if self.resuming and not self.ordered and age <= RECONNECT_WINDOW:
            # Two confirmed sleepers just before a short interruption. Only
            # restore both after a fresh run of independently advancing pairs.
            recent = [pair for pair in self.pairs if now - pair.at <= 5]
            if (
                len(recent) >= 3
                and recent[-1].at - recent[0].at >= OCCUPANCY_DELAY
                and all(pair.separate for pair in recent)
            ):
                return True

        uncertain_order = not self.ordered or self.resuming
        window = (
            SEPARATION_WINDOW
            if matches or uncertain_order or not self.echo
            else SETTLING_WINDOW
        )
        if age < window:
            return False
        recent = [pair for pair in self.pairs if now - pair.at < window]
        return (
            len(recent) >= MIN_PAIRS
            and recent[-1].at - recent[0].at >= window * 0.75
            and sum(pair.separate for pair in recent) >= 0.9 * len(recent)
        )

    def _still_ambiguous(self, age: float, matches: int) -> bool:
        """Time waiting for usable rates cannot substitute for comparisons."""
        if len(self.pairs) < MIN_PAIRS:
            return True
        span = self.pairs[-1].at - self.pairs[0].at
        if age >= ECHO_WINDOW and span >= ECHO_WINDOW * 0.75:
            return matches * 10 >= len(self.pairs)
        if (
            not self.resuming
            and age >= ACQUISITION_WINDOW
            and span >= ACQUISITION_WINDOW * 0.75
        ):
            if self.ordered and matches < 3:
                return False
            # Without an arrival order, a lack of matches alone is inconclusive.
            if (
                not matches
                and sum(p.separate for p in self.pairs) >= len(self.pairs) / 2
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
        self._prior_pair: tuple[_Tracker, _Tracker, bool, float] | None = None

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
        """Remember an ordered echo or two confirmed sleepers, never rates."""
        overlap, self._overlap = self._overlap, None
        if (
            overlap
            and overlap.ordered
            and overlap.echo
            and sum(p.close for p in overlap.pairs) >= 3
        ):
            first, second = overlap.first, overlap.second
            ordered = True
        elif all(t.reading and t.reading.occupied for t in self._sides.values()):
            first, second = self._sides.values()
            ordered = False
        else:
            return
        last = min(first.last_tick, second.last_tick)
        self._prior_pair = first, second, ordered, last + RECONNECT_WINDOW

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
        if self._prior_pair is None:
            return
        prior, self._prior_pair = self._prior_pair, None
        first, second, ordered, until = prior
        if now >= until:
            return
        for tracker in (first, second):
            if tracker.since is None:
                if not tracker.idle:
                    return  # Clear, invalid or missing.
            elif now - tracker.since > OCCUPANCY_DELAY:
                return  # One side returned by itself.
        if first.since is None or second.since is None:
            self._prior_pair = prior
            return
        # The returning snapshot is a baseline, never evidence of agreement.
        self._overlap = _Overlap(
            first, second, now, ordered=ordered, resuming=True, paired_at=now
        )

    def update(self, status: Status, now: float) -> None:
        self.expire(now)
        left, right = self._sides.values()
        before = (left.active, right.active)
        for side, tracker in self._sides.items():
            tracker.update(status.zones[side].report, now)
        self.expire(now)
        self._resume_overlap(now)
        if not left.active or not right.active:
            self._overlap = None
            return

        # Start one comparison per interval of joint activity, however long
        # the first sleeper has been in bed. Don't restart a resolved pair.
        if self._overlap is None and not all(before):
            first, second = (left, right) if before[0] else (right, left)
            if first.secondary:
                # The earlier sleeper briefly cleared while the other pad
                # was still masked. Keep the established order on return.
                first.withhold()
                self._overlap = _Overlap(second, first, now)
            else:
                # A tie, two startup readings, or a brief clear of a tied
                # pair gives no basis for choosing a physical side.
                ordered = any(before) and (
                    (first.reading is not None and first.reading.occupied is True)
                    or (
                        first.arrival is not None
                        and first.arrival < now
                        and not (first.reading and first.reading.possible_echo)
                    )
                )
                self._overlap = _Overlap(first, second, now, ordered=ordered)

        pair = self._overlap
        if pair is None:
            return
        if not pair.update(now):
            self._overlap = None
            return
        if not pair.echo:
            return
        if not pair.ordered:
            pair.first.withhold(secondary=False)
        # A slower first clock must not let the other pad confirm first.
        pair.second.withhold(secondary=pair.ordered)
