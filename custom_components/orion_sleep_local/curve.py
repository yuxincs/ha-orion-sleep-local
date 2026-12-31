"""A nightly schedule with optional named points and a Daytime shutoff.

Repeated wall times run once, at their first occurrence. Missing times snap to
the end of the DST gap. If boundaries coincide, the latest phase wins. Gradual
changes are evenly spaced in elapsed time between nightly points. Named
points after Daytime are discrete changes until the next Bedtime.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from itertools import pairwise

PHASES = ("bedtime", "early_night", "late_night", "wake_up")
CURVE_PHASES = (*PHASES, "daytime")
# Keep the full profile small enough to publish with the phase sensor.
MAX_CURVE_POINTS = 24
MAX_POINT_NAME = 32
_INVALID_NAME = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]")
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
    point_index: int = 0
    phase_name: str | None = None
    after_wake: bool = False


@dataclass(frozen=True, slots=True)
class _Point:
    """Store whole degrees in the profile's original unit."""

    clock: time
    temperature: int
    name: str | None = None

    @classmethod
    def parse(cls, raw: object, unit: str, *, from_storage: bool) -> _Point:
        if not isinstance(raw, dict) or raw.keys() not in (
            {"time", "temperature"},
            {"time", "temperature", "name"},
        ):
            raise ValueError("Expected a time, temperature and optional name")
        name = None
        if "name" in raw:
            name = raw["name"]
            if not isinstance(name, str) or _INVALID_NAME.search(name):
                raise ValueError("Use a single line of text for the point name")
            name = name.strip()
            if len(name) > MAX_POINT_NAME:
                raise ValueError(
                    f"Use at most {MAX_POINT_NAME} characters for the point name"
                )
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
        return cls(time.fromisoformat(clock), int(value), name)


def _name_points(points: tuple[_Point, ...]) -> tuple[_Point, ...]:
    """Give blank names the next free number, reserving names on later points."""
    used = {p.name for p in points if p.name}
    candidates = (f"Point {i}" for i in range(1, len(points) + 1))
    defaults = (name for name in candidates if name not in used)
    return tuple(replace(p, name=next(defaults)) if p.name == "" else p for p in points)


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
        """Validate the fixed phases and sort extra points around Bedtime."""
        if not isinstance(raw, dict) or raw.keys() != {"mode", "unit", "points"}:
            raise ValueError("A profile requires only mode, unit and points")
        mode, unit, values = raw["mode"], raw["unit"], raw["points"]
        if mode not in ("steps", "gradual") or unit not in ("°C", "°F"):
            raise ValueError("Invalid profile mode or unit")
        minimum = len(PHASES) if from_storage else len(CURVE_PHASES)
        if (
            not isinstance(values, list)
            or not minimum <= len(values) <= MAX_CURVE_POINTS
        ):
            raise ValueError(
                "A profile requires five points plus optional named points"
            )
        points = tuple(
            _Point.parse(value, unit, from_storage=from_storage) for value in values
        )
        # Only unnamed points identify the fixed phases, in input order.
        # Sorting must never silently swap their roles.
        legacy = len(points) == len(PHASES)
        fixed = tuple(p for p in points if p.name is None)
        if len(fixed) != len(PHASES if legacy else CURVE_PHASES):
            raise ValueError("Only additional points may have names")
        if len({p.clock for p in points}) != len(points):
            raise ValueError("Use a distinct time for each point")

        def order(point: _Point) -> tuple[bool, time]:
            return point.clock < fixed[0].clock, point.clock

        if any(order(a) >= order(b) for a, b in pairwise(fixed)):
            raise ValueError("Times must increase from bedtime until the next bedtime")
        if legacy:
            points = _upgrade_four_points(points)
        else:
            points = tuple(sorted(points, key=order))
        return cls(mode, unit, _name_points(points))

    def as_dict(self) -> dict[str, object]:
        """Return a fresh JSON-compatible profile without losing display precision."""
        return {
            "mode": self.mode,
            "unit": self.unit,
            "points": [
                {
                    "time": p.clock.isoformat(timespec="minutes"),
                    "temperature": p.temperature,
                    **({"name": p.name} if p.name is not None else {}),
                }
                for p in self.points
            ],
        }

    def _celsius(self, temperature: int) -> float:
        if self.unit == "°C":
            return temperature
        return round((temperature - 32) * 5 / 9, 2)

    @property
    def _fixed_indices(self) -> tuple[int, ...]:
        return tuple(i for i, point in enumerate(self.points) if point.name is None)

    @property
    def wake_index(self) -> int:
        """Return the position of Wake-up including any earlier custom points."""
        return self._fixed_indices[CURVE_PHASES.index("wake_up")]

    @property
    def daytime_index(self) -> int:
        """Return the conditional shutoff's position in the full profile."""
        return self._fixed_indices[CURVE_PHASES.index("daytime")]

    def _point_time(self, night: date, point: _Point, tz: tzinfo) -> datetime:
        day = night + _DAY if point.clock < self.points[0].clock else night
        return _instant(day, point.clock, tz)

    def phase_time(self, night: date, phase: str, tz: tzinfo) -> datetime:
        """Get a fixed phase's UTC instant from the local date of Bedtime."""
        index = self._fixed_indices[CURVE_PHASES.index(phase)]
        return self._point_time(night, self.points[index], tz)

    def daytime(self, wake: Snapshot, zone: tzinfo) -> Snapshot | None:
        """Daytime can cut short the remaining morning points after Wake-up."""
        if not wake.after_wake:
            return None
        latest = self.phase_time(wake.night, "daytime", zone)
        if latest >= self.phase_time(wake.night + _DAY, "bedtime", zone):
            # A DST gap can move this point onto the next bedtime.
            return None
        following = self.next_idle(latest.astimezone(zone))
        index = self.daytime_index
        return replace(
            wake,
            phase="daytime",
            phase_at=latest,
            target=self._celsius(self.points[index].temperature),
            point_index=index,
            phase_name=None,
            next_at=following.phase_at,
            next_target=following.target,
            next_phase_at=following.phase_at,
            next_phase_target=following.target,
        )

    def _cycle(self, now: datetime) -> tuple[date, datetime, tzinfo]:
        """Resolve the local Bedtime date, instant and time zone of a query."""
        zone = now.tzinfo
        if zone is None or now.utcoffset() is None:
            raise ValueError("A timezone-aware local time is required")
        utc = now.astimezone(UTC)
        night = utc.astimezone(zone).date()
        if utc < self.phase_time(night, "bedtime", zone):
            night -= _DAY

        return night, utc, zone

    def next_idle(self, now: datetime) -> Snapshot:
        """Return the next post-Daytime point or next Bedtime, strictly after now."""
        night, utc, zone = self._cycle(now)
        for point in self.points[self.daytime_index + 1 :]:
            when = self._point_time(night, point, zone)
            if when > utc:
                break
        else:
            when = self.phase_time(night + _DAY, "bedtime", zone)
        # Resolve all points sharing this instant, including DST gap collisions.
        return self.at(when.astimezone(zone))

    def at(self, now: datetime) -> Snapshot:
        """Resolve clock-driven points independently of occupancy."""
        night, utc, zone = self._cycle(now)
        # Daytime is conditional. Keep each clock-driven point's real index
        # even for a named change that follows the shutoff.
        daytime = self.daytime_index
        indices = [i for i in range(len(self.points)) if i != daytime]
        # Include tomorrow's points so a gap that spans bedtime can also
        # collapse the following phase into the same instant.
        starts = [
            self._point_time(day, self.points[i], zone)
            for day in (night, night + _DAY)
            for i in indices
        ]
        position = bisect_right(starts, utc) - 1
        start, end = starts[position], starts[position + 1]
        upcoming = bisect_right(starts, end) - 1
        index = indices[position]
        point = self.points[index]
        target = point.temperature
        endpoint = self.points[indices[upcoming % len(indices)]].temperature
        next_at, next_target = end, endpoint

        # Take one step per degree in the saved unit, then convert for the hub.
        count = abs(endpoint - target)
        # The positions before Daytime still match the original indices.
        # A change into the idle period or the next Bedtime is always a step.
        if self.mode == "gradual" and upcoming < daytime and count:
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

        phase = (
            "custom"
            if point.name is not None
            else PHASES[self._fixed_indices.index(index)]
        )
        return Snapshot(
            night=night,
            phase=phase,
            point_index=index,
            phase_name=point.name,
            after_wake=index >= self.wake_index,
            target=self._celsius(target),
            phase_at=start,
            next_at=next_at,
            next_target=self._celsius(next_target),
            next_phase_at=end,
            next_phase_target=self._celsius(endpoint),
        )
