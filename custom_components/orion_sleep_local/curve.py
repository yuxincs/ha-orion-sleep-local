"""Four nightly points followed by an occupancy-triggered daytime step.

Repeated wall times run once, at their first occurrence. Missing times snap to
the end of the DST gap. If boundaries coincide, the latest phase wins. Gradual
changes are evenly spaced in elapsed time between these resolved boundaries.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from itertools import pairwise

PHASES = ("bedtime", "early_night", "late_night", "wake_up")
CURVE_PHASES = (*PHASES, "daytime")
_DAY = timedelta(days=1)
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


@dataclass(frozen=True, slots=True)
class Snapshot:
    """All event times are UTC. Targets are Celsius, ready for the hub."""

    night: date
    phase: str
    target: float
    phase_at: datetime
    next_at: datetime
    next_target: float
    next_phase_at: datetime
    next_phase_target: float


@dataclass(frozen=True, slots=True)
class _Point:
    """Store whole degrees in the profile's original unit."""

    clock: time
    temperature: int

    @classmethod
    def parse(cls, raw: object, unit: str, *, from_storage: bool) -> _Point:
        if not isinstance(raw, dict) or raw.keys() != {"time", "temperature"}:
            raise ValueError("Each point requires only time and temperature")
        clock, value = raw["time"], raw["temperature"]
        if not isinstance(clock, str) or not _TIME.fullmatch(clock):
            raise ValueError("Use 24-hour HH:MM times")
        low, high = (10, 45) if unit == "°C" else (50, 113)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"Temperature must be between {low} and {high} {unit}")
        if not value.is_integer():
            # Earlier Celsius profiles allowed half degrees. Round ties up,
            # matching Math.round in the editor, only when loading old data.
            if not from_storage or unit != "°C" or value % 1 != 0.5:
                raise ValueError("Use whole degrees")
            value += 0.5
        return cls(time.fromisoformat(clock), int(value))


def _instant(day: date, clock: time, zone: tzinfo) -> datetime:
    """Resolve a wall time to its first occurrence or the first instant after a gap."""
    local = datetime.combine(day, clock, zone)
    end = local.astimezone(UTC)
    if end.astimezone(zone) == local:
        return end

    # A nonexistent local time maps to opposite sides of the gap under the two
    # fold settings. Locate the transition without assuming a one-hour jump.
    start = local.replace(fold=1).astimezone(UTC)
    while end - start > timedelta.resolution:
        mid = start + (end - start) // 2
        if mid.astimezone(zone) < local:
            start = mid
        else:
            end = mid
    return end


def _upgrade_four_points(points: tuple[_Point, ...]) -> tuple[_Point, ...]:
    """Keep the wake target and place Daytime up to two hours after wake-up."""

    def shift(point: _Point, minutes: int) -> _Point:
        total = point.clock.hour * 60 + point.clock.minute + minutes
        return replace(point, clock=time(*divmod(total % 1440, 60)))

    bedtime, wake = points[0].clock, points[-1].clock
    gap = ((bedtime.hour - wake.hour) * 60 + bedtime.minute - wake.minute) % 1440
    updated = [*points, shift(points[-1], min(120, gap - 1))]
    # A 23 h 59 min legacy night has no free minute. Keep bedtime fixed
    # and move only the colliding points one minute earlier.
    for i in range(len(points) - 1, 0, -1):
        if updated[i].clock != updated[i + 1].clock:
            break
        updated[i] = shift(updated[i], -1)
    return tuple(updated)


@dataclass(frozen=True, slots=True)
class Curve:
    """One recurring profile in the user's chosen display unit."""

    mode: str
    unit: str
    points: tuple[_Point, ...]

    @classmethod
    def parse(cls, raw: object, *, from_storage: bool = False) -> Curve:
        """Validate the complete profile, including a single wrap at midnight."""
        if not isinstance(raw, dict) or raw.keys() != {"mode", "unit", "points"}:
            raise ValueError("A profile requires only mode, unit and points")
        mode, unit, values = raw["mode"], raw["unit"], raw["points"]
        if mode not in ("steps", "gradual") or unit not in ("°C", "°F"):
            raise ValueError("Invalid profile mode or unit")
        if not isinstance(values, list) or (
            len(values) != len(CURVE_PHASES)
            and not (from_storage and len(values) == len(PHASES))
        ):
            raise ValueError("A profile requires five points")
        points = tuple(
            _Point.parse(value, unit, from_storage=from_storage) for value in values
        )
        bedtime = points[0].clock
        order = [(p.clock < bedtime, p.clock) for p in points]
        if any(a >= b for a, b in pairwise(order)):
            raise ValueError("Times must increase from bedtime until the next bedtime")
        if len(points) == len(PHASES):
            points = _upgrade_four_points(points)
        return cls(mode, unit, points)

    def as_dict(self) -> dict[str, object]:
        """Return a fresh JSON-compatible profile without losing display precision."""
        return {
            "mode": self.mode,
            "unit": self.unit,
            "points": [
                {
                    "time": p.clock.isoformat(timespec="minutes"),
                    "temperature": p.temperature,
                }
                for p in self.points
            ],
        }

    def _celsius(self, temperature: int) -> float:
        if self.unit == "°C":
            return temperature
        return round((temperature - 32) * 5 / 9, 2)

    def phase_time(self, night: date, phase: str, tz: tzinfo) -> datetime:
        """Get a phase's UTC instant from the local date on which bedtime falls."""
        index = CURVE_PHASES.index(phase)
        clock = self.points[index].clock
        day = night + _DAY if clock < self.points[0].clock else night
        return _instant(day, clock, tz)

    def daytime(self, wake: Snapshot, zone: tzinfo) -> Snapshot | None:
        """Daytime is a single step with a deadline, never part of a ramp."""
        if wake.phase != "wake_up":
            return None
        latest = self.phase_time(wake.night, "daytime", zone)
        if latest >= wake.next_at:
            # A DST gap can move this point onto the next bedtime.
            return None
        return replace(
            wake,
            phase="daytime",
            phase_at=latest,
            target=self._celsius(self.points[-1].temperature),
        )

    def at(self, now: datetime) -> Snapshot:
        """Resolve the four clock-driven phases independently of occupancy."""
        zone = now.tzinfo
        if zone is None or now.utcoffset() is None:
            raise ValueError("A timezone-aware local time is required")
        utc = now.astimezone(UTC)
        night = utc.astimezone(zone).date()
        if utc < self.phase_time(night, "bedtime", zone):
            night -= _DAY

        # Include tomorrow's points so a gap that spans bedtime can also
        # collapse the following phase into the same instant.
        starts = [
            self.phase_time(day, phase, zone)
            for day in (night, night + _DAY)
            for phase in PHASES
        ]
        index = bisect_right(starts, utc) - 1
        start, end = starts[index], starts[index + 1]
        upcoming = bisect_right(starts, end) - 1
        target = self.points[index].temperature
        endpoint = self.points[upcoming % len(PHASES)].temperature
        next_at, next_target = end, endpoint

        # Take one step per degree in the saved unit, then convert for the hub.
        count = abs(endpoint - target)
        if self.mode == "gradual" and upcoming < len(PHASES) and count:
            direction = 1 if endpoint > target else -1
            duration = end - start
            completed = (utc - start) * count // duration
            target += direction * completed
            next_target = target + direction
            # Round each deadline up to the first representable microsecond,
            # so a timer fired exactly on it never schedules itself again.
            next_at = (
                start
                + (duration * (completed + 1) + timedelta(microseconds=count - 1))
                // count
            )

        return Snapshot(
            night=night,
            phase=PHASES[index],
            target=self._celsius(target),
            phase_at=start,
            next_at=next_at,
            next_target=self._celsius(next_target),
            next_phase_at=end,
            next_phase_target=self._celsius(endpoint),
        )
