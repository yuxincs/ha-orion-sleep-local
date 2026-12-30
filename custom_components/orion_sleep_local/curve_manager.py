"""Event-driven nightly profiles. Only the bedtime boundary can start a side."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import Event, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import (
    COMMAND_TIMEOUT,
    CONF_CURVE_UPTIME_MS,
    DOMAIN,
    PUBLISH_TIMEOUT,
    RECONNECT_WINDOW,
    SIDES,
)
from .curve import PHASES, Curve, Snapshot
from .protocol import Status

if TYPE_CHECKING:
    from .coordinator import OrionCoordinator

_LOGGER = logging.getLogger(__name__)
_OPTIONS = "temperature_curves"
_DAY = timedelta(days=1)
_MAX_LAG = timedelta(seconds=RECONNECT_WINDOW)


@dataclass(frozen=True, slots=True)
class CurveView:
    """State shared by the switch, phase sensor, timestamp sensor and card."""

    enabled: bool
    phase: str
    next_at: datetime | None
    attributes: dict[str, Any]


@dataclass(slots=True)
class _Plan:
    """A saved schedule and overrides, plus the current listener and command."""

    curve: Curve | None = None
    revision: int = 0
    enabled: bool = False
    paused: bool = False
    hold_until: datetime | None = None
    skip_until: datetime | None = None
    daytime: Snapshot | None = None
    rounded_wake: bool = False
    daytime_applied: date | None = None
    awaiting_report: bool = False
    expected: float | None = None
    generation: int = 0
    cancel: Callable[[], None] | None = None

    def as_options(self) -> dict[str, Any]:
        """Keep deadlines absolute. Commands, listeners and telemetry stay local."""
        assert self.curve
        saved = {
            "curve": self.curve.as_dict(),
            "revision": self.revision,
            "enabled": self.enabled,
            "paused": self.paused,
        }
        if self.enabled and not self.paused:
            saved["time_zone"] = str(dt_util.get_default_time_zone())
            if self.skip_until:
                saved["skip_until"] = self.skip_until.isoformat()
            elif self.hold_until:
                saved["hold_until"] = self.hold_until.isoformat()
            elif self.daytime:
                saved["daytime_until"] = self.daytime.phase_at.isoformat()
                if self.rounded_wake:
                    saved["rounded_wake"] = True
            elif self.daytime_applied:
                saved["daytime_applied"] = self.daytime_applied.isoformat()
        return saved

    @property
    def skipping(self) -> bool:
        # A manual request can arrive at the deadline before the timer runs.
        return self.skip_until is not None and dt_util.utcnow() < self.skip_until

    def invalidate(self) -> None:
        """Invalidate timer callbacks and writes still waiting on the bed lock."""
        self.generation += 1
        if self.cancel:
            self.cancel()
            self.cancel = None


def _deadline(item: dict[str, Any], key: str) -> datetime | None:
    """An absent deadline is normal. An ambiguous one cannot authorize a start."""
    if key not in item:
        return None
    value = datetime.fromisoformat(item[key])
    if value.tzinfo is None:
        raise ValueError("Missing time zone")
    return value.astimezone(UTC) if value > dt_util.utcnow() else None


def _invalid(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


def _running(status: Status | None, side: str) -> bool:
    return bool(status and status.system == "SYSTEM_ON" and status.zones[side].enabled)


def _starting(status: Status | None, side: str) -> bool:
    return bool(status and status.system == "PENDING_ON" and status.zones[side].enabled)


def _warning(status: Status) -> bool:
    return bool(status.fault or status.safety_ok is False or status.check_water)


def _incomplete(status: Status, side: str) -> bool:
    zone = status.zones[side]
    return (
        status.fault is None
        or status.safety_ok is None
        or status.check_water is None
        or status.system is None
        or zone.enabled is None
        or (zone.enabled and zone.target is None)
    )


def _unsafe(status: Status, side: str) -> bool:
    return (
        _warning(status)
        or _incomplete(status, side)
        or status.system not in ("SYSTEM_ON", "SYSTEM_OFF", "PENDING_ON")
    )


class CurveManager:
    """One single-shot listener per enabled side, independent of the dashboard."""

    def __init__(self, bed: OrionCoordinator, entry: ConfigEntry) -> None:
        self.bed = bed
        self.entry = entry
        self._plans = {side: _Plan() for side in SIDES}
        self._views: dict[str, CurveView] = {}
        self._closed = False
        self._starting_bedtime = False
        saved = entry.options.get(_OPTIONS, {})
        for side in SIDES:
            item = saved.get(side) if isinstance(saved, dict) else None
            if item is not None:
                try:
                    self._plans[side] = self._restore(item)
                except ValueError, TypeError, KeyError, OverflowError:
                    _LOGGER.warning("Ignoring invalid saved %s curve", side)
            self._refresh(side)
        # Normalize old profiles and expired overrides together.
        self._persist()
        entry.async_on_unload(
            bed.hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, self._config_updated)
        )

    @staticmethod
    def _restore(item: dict[str, Any]) -> _Plan:
        curve = Curve.parse(item["curve"], from_storage=True)
        revision = item["revision"]
        if type(revision) is not int or revision < 1:
            raise ValueError
        # Retire drafts based on old targets and make HA write integer JSON
        # even for whole-valued floats, since Python considers 21.0 == 21.
        points = item["curve"]["points"]
        if any(type(p["temperature"]) is float for p in points):
            revision += 1
        enabled = item.get("enabled") is True
        # Older versions saved "enabled" even when paused or skipping. Require
        # one explicit Resume before trusting an enabled legacy profile.
        plan = _Plan(curve=curve, revision=revision, enabled=enabled, paused=enabled)
        if (
            not enabled
            or item.get("paused") is not False
            or item.get("time_zone") != str(dt_util.get_default_time_zone())
        ):
            return plan
        try:
            overrides = {"hold_until", "skip_until", "daytime_until", "daytime_applied"}
            if len(overrides.intersection(item)) > 1:
                raise ValueError("Conflicting overrides")
            plan.hold_until = _deadline(item, "hold_until")
            plan.skip_until = _deadline(item, "skip_until")
            if latest := _deadline(item, "daytime_until"):
                now = dt_util.now()
                daytime = curve.daytime(curve.at(now), now.tzinfo)
                if daytime and daytime.phase_at == latest:
                    plan.daytime = daytime
                    # The hub still has the old Wake-up target. Remember that
                    # for this pending morning only, even over another reload.
                    wake = points[PHASES.index("wake_up")]["temperature"]
                    plan.rounded_wake = curve.unit == "°C" and (
                        wake % 1 == 0.5 or item.get("rounded_wake") is True
                    )
            if "daytime_applied" in item:
                plan.daytime_applied = date.fromisoformat(item["daytime_applied"])
        except ValueError, TypeError, OverflowError:
            # Keep a valid profile editable even if its override is corrupt.
            _LOGGER.warning("Pausing a curve with invalid saved override data")
            return plan
        plan.paused = False
        plan.awaiting_report = True
        return plan

    def _persist(self) -> None:
        """Write changed profiles together, leaving unrelated options intact."""
        if self._closed:
            return
        saved = self.entry.options.get(_OPTIONS, {})
        profiles = dict(saved) if isinstance(saved, dict) else {}
        for side, plan in self._plans.items():
            if plan.curve is not None:
                profiles[side] = plan.as_options()
        if profiles and profiles != saved:
            self._save_options({**self.entry.options, _OPTIONS: profiles})

    def _save_options(self, options: dict[str, Any]) -> None:
        """Remember uptime on setting changes and clean shutdown only."""
        if any(p.enabled and not p.paused for p in self._plans.values()):
            if self.bed.last_uptime is not None:
                options[CONF_CURVE_UPTIME_MS] = self.bed.last_uptime
        else:
            options.pop(CONF_CURVE_UPTIME_MS, None)
        if options != self.entry.options:
            self.bed.hass.config_entries.async_update_entry(self.entry, options=options)

    def view(self, side: str) -> CurveView:
        view = self._views[side]
        if self.bed.recovering and view.enabled and not self._plans[side].paused:
            return replace(
                view, attributes={**view.attributes, "status": "reconnecting"}
            )
        return view

    @callback
    def reconnected(self) -> None:
        """Re-arm only a deadline that actually fell during this short gap."""
        if self._closed:
            return
        for side, plan in self._plans.items():
            due = self._views[side].next_at
            if due and due <= dt_util.utcnow():
                # The original timer may still be queued. Retire it, along
                # with any earlier gradual step waiting for confirmation.
                plan.invalidate()
                self._schedule(side, plan.generation, due)

    def reserves_power(self, commands: int = 1) -> bool:
        """Leave time for each occupancy command to finish before bedtime."""
        window = timedelta(seconds=commands * (PUBLISH_TIMEOUT + COMMAND_TIMEOUT))
        return self._starting_bedtime or any(
            view.attributes["active"]
            or view.attributes["status"] == "starting"
            or (
                not view.attributes["daytime_pending"]
                and view.next_at is not None
                and view.next_at <= dt_util.utcnow() + window
            )
            for view in self._views.values()
        )

    @callback
    def close(self) -> None:
        """Retire listeners and in-flight work without pausing the saved schedules."""
        self._closed = True
        for plan in self._plans.values():
            plan.invalidate()
        self._save_options(dict(self.entry.options))

    @callback
    def _config_updated(self, event: Event) -> None:
        if "time_zone" in event.data:
            # Switching time zones must not move an active night under the user.
            self.interrupt()
            self.bed.async_update_listeners()

    @callback
    def interrupt(self, *, preserve_bedtimes: bool = False) -> None:
        """Pause active nights. A telemetry gap need not cancel a future bedtime."""
        if self._closed:
            return
        for side, plan in self._plans.items():
            if not plan.enabled:
                continue
            if preserve_bedtimes and plan.daytime:
                # A lost report must never be interpreted as an empty bed.
                # Drop this morning's adjustment, keeping the next bedtime.
                plan.daytime = None
                self._refresh(side)
            view = self._views[side]
            if (
                preserve_bedtimes
                and view.attributes["status"] in {"scheduled", "waiting", "skipped"}
                and view.next_at is not None
                and view.next_at > dt_util.utcnow()
            ):
                continue
            plan.paused = True
            self._refresh(side)
        self._persist()

    async def save(
        self,
        side: str,
        raw: object,
        *,
        expected_revision: int | None = None,
    ) -> None:
        """Save a full, validated profile. Editing never applies a temperature."""
        plan = self._plans[side]
        if self._closed:
            raise _invalid("offline")
        if expected_revision is not None and plan.revision != expected_revision:
            raise _invalid("curve_changed")
        try:
            curve = Curve.parse(raw)
        except (ValueError, OverflowError, TypeError) as err:
            raise _invalid("invalid_curve") from err
        # Keep overrides attached to the edited schedule. In particular, moving
        # bedtime across midnight must not shorten a skip by a whole night.
        now = dt_util.now()
        utc = now.astimezone(UTC)
        if plan.hold_until and plan.hold_until > utc:
            plan.hold_until = curve.at(now).next_phase_at
        if plan.skip_until and plan.skip_until > utc:
            previous = plan.skip_until
            day = dt_util.as_local(previous).date()
            zone = dt_util.get_default_time_zone()
            starts = (
                curve.phase_time(day + shift * _DAY, "bedtime", zone)
                for shift in (1, 0, -1)
            )
            plan.skip_until = min(
                (start for start in starts if start > utc),
                key=lambda start: abs(start - previous),
            )
        if plan.daytime:
            updated = curve.daytime(curve.at(now), now.tzinfo)
            plan.daytime = updated if updated and updated.phase_at > utc else None
            if plan.rounded_wake and plan.curve:
                wake = PHASES.index("wake_up")
                plan.rounded_wake = (
                    curve.unit == plan.curve.unit
                    and curve.points[wake].temperature
                    == plan.curve.points[wake].temperature
                )
        plan.curve = curve
        plan.revision += 1
        self._changed(side)

    def _changed(self, side: str) -> None:
        self._refresh(side)
        self._persist()
        self.bed.occupancy_power.update_timer()
        self.bed.async_update_listeners()

    def _refresh(self, side: str, status: Status | None = None) -> None:
        """Publish the next real change, not intermediate ticks during a hold."""
        plan = self._plans[side]
        plan.invalidate()
        now = dt_util.now()
        utc = now.astimezone(UTC)
        if plan.hold_until and utc >= plan.hold_until:
            plan.hold_until = None
        if plan.skip_until and utc >= plan.skip_until:
            plan.skip_until = None
        snapshot = plan.curve.at(now) if plan.curve and plan.enabled else None
        active = bool(snapshot and snapshot.phase != "wake_up")
        when: datetime | None = None
        target: float | None = None
        if plan.curve is None:
            state = "unconfigured"
        elif snapshot is None:
            state = "off"
        elif plan.paused or self._closed:
            state = "paused"
        elif plan.awaiting_report:
            # Do not arm even a future bedtime until the bed has checked in.
            state = "reconnecting"
        elif plan.skip_until:
            state = "skipped"
            when = plan.skip_until
            target = plan.curve.at(dt_util.as_local(when)).target
        elif _starting(status or self.bed.last_status, side):
            # Wait for SYSTEM_ON before scheduling adjustments. Losing contact
            # during startup interrupts this night, even before the first step.
            state = "starting"
        elif not _running(status or self.bed.last_status, side):
            # Enabling or resuming mid-night never starts a side immediately.
            state = "scheduled"
            when = plan.curve.phase_time(snapshot.night + _DAY, "bedtime", now.tzinfo)
            target = plan.curve.at(dt_util.as_local(when)).target
        elif plan.hold_until:
            state = "hold"
            when = plan.hold_until
            target = plan.curve.at(dt_util.as_local(when)).target
        else:
            state = "following" if active else "waiting"
            when, target = snapshot.next_at, snapshot.next_target
        if state not in {"waiting", "reconnecting"} or not snapshot:
            plan.daytime = None
            plan.daytime_applied = None
        else:
            if plan.daytime_applied != snapshot.night or snapshot.phase != "wake_up":
                plan.daytime_applied = None
            if state == "waiting" and plan.daytime:
                when, target = plan.daytime.phase_at, plan.daytime.target
        if plan.daytime is None:
            plan.rounded_wake = False
        if when and when.microsecond:
            # Keep the timer and whole-second timestamp sensor aligned without
            # applying a gradual step before the new level takes effect.
            when = when.replace(microsecond=0) + timedelta(seconds=1)
            assert plan.curve
            target = plan.curve.at(dt_util.as_local(when)).target
        show_phase = state in {"following", "waiting", "hold"}
        phase = snapshot.phase if snapshot and show_phase else "none"
        self._views[side] = CurveView(
            enabled=plan.enabled,
            phase="daytime" if plan.daytime_applied and show_phase else phase,
            next_at=when,
            attributes={
                "curve": plan.curve.as_dict() if plan.curve else None,
                "revision": plan.revision,
                "starts_at_bedtime": True,
                "status": state,
                "active": active and show_phase,
                "daytime_pending": state == "waiting" and plan.daytime is not None,
                "planned_temperature": (
                    snapshot.target if snapshot and active and show_phase else None
                ),
                "next_at": when.isoformat() if when else None,
                "next_temperature": target,
            },
        )
        if when:
            self._schedule(side, plan.generation, when)

    def _schedule(self, side: str, generation: int, due: datetime) -> None:
        plan = self._plans[side]

        async def fire(_when: datetime) -> None:
            self.bed.check_connection()
            if self._closed or generation != plan.generation:
                return
            plan.cancel = None
            if self.bed.recovering:
                # Keep the original due time for the first live report.
                return
            if plan.daytime:
                self._finish_daytime(side)
                return
            now = dt_util.now()
            assert plan.curve
            current = plan.curve.at(now)
            # No catch-up after sleep or a large wall-clock jump.
            utc = now.astimezone(UTC)
            if not timedelta() <= utc - due < _MAX_LAG or (
                current.phase == "wake_up" and due > current.phase_at
            ):
                self._changed(side)
                return
            if current.phase == "wake_up" and _running(self.bed.data, side):
                # Only an actual wake-up event can arm this morning's point.
                # Saving a curve or resuming during the day never does.
                plan.daytime = plan.curve.daytime(current, now.tzinfo)
                if plan.daytime and (
                    self.bed.presence == "empty" or plan.daytime.phase_at <= utc
                ):
                    self._finish_daytime(side)
                    return
            self._changed(side)
            if plan.paused or plan.skip_until or plan.hold_until:
                return
            try:
                if _running(self.bed.data, side):
                    await self._apply(side, current)
                elif (
                    self.bed.data
                    and current.phase != "wake_up"
                    and due
                    == plan.curve.phase_time(current.night, "bedtime", now.tzinfo)
                ):
                    await self._bedtime(side, current, due, now)
            except HomeAssistantError as err:
                _LOGGER.warning("Could not apply %s temperature curve: %s", side, err)

        if due <= dt_util.utcnow():
            self.bed.hass.async_create_task(fire(due), f"Orion {side} curve recovery")
        else:
            plan.cancel = async_track_point_in_utc_time(self.bed.hass, fire, due)

    @callback
    def observe_occupancy(self) -> None:
        """Only two fresh, clear sensors can bring a daytime point forward."""
        if self._closed:
            return
        for side, plan in self._plans.items():
            if (
                plan.daytime
                and not plan.awaiting_report
                and self.bed.presence == "empty"
            ):
                self._finish_daytime(side)

    def _finish_daytime(self, side: str) -> None:
        """Claim the point once, cancelling its other trigger before yielding."""
        plan = self._plans[side]
        daytime = plan.daytime
        assert daytime
        plan.daytime = None
        self._changed(side)
        if dt_util.utcnow() >= min(
            daytime.phase_at + _MAX_LAG, daytime.next_at
        ) or not _running(self.bed.data, side):
            return
        generation = plan.generation

        async def apply() -> None:
            if self._closed or generation != plan.generation:
                return
            try:
                await self._apply(side, daytime)
            except HomeAssistantError as err:
                _LOGGER.warning("Could not apply %s daytime temperature: %s", side, err)
                return
            if generation == plan.generation:
                plan.daytime_applied = daytime.night
                self._changed(side)

        self.bed.hass.async_create_task(apply(), f"Orion {side} daytime temperature")

    async def _bedtime(
        self, side: str, current: Snapshot, due: datetime, now: datetime
    ) -> None:
        """Claim simultaneous starts before yielding, then confirm them together."""
        starts = {side: current}
        for other, plan in self._plans.items():
            if (
                other == side
                or not plan.curve
                or self._views[other].next_at != due
                or _running(self.bed.data, other)
            ):
                continue
            snapshot = plan.curve.at(now)
            if (
                snapshot.phase != "wake_up"
                and plan.curve.phase_time(snapshot.night, "bedtime", now.tzinfo) == due
            ):
                starts[other] = snapshot
                # Invalidate its original callback even if already queued.
                self._changed(other)

        generations = {key: self._plans[key].generation for key in starts}

        def valid() -> bool:
            # Recheck at the front of the command queue and again before SYSTEM ON.
            utc = dt_util.utcnow()
            return (
                not self._closed
                and timedelta() <= utc - due < _MAX_LAG
                and all(
                    self._plans[key].generation == generations[key]
                    and utc < snapshot.next_phase_at
                    for key, snapshot in starts.items()
                )
            )

        def targets() -> dict[str, float]:
            # Recompute the current gradual step if startup was interrupted.
            now = dt_util.now()
            values = {}
            for key in starts:
                curve = self._plans[key].curve
                assert curve
                values[key] = curve.at(now).target
            return values

        self._starting_bedtime = True
        try:
            await self.bed.start_curve_sides(targets, valid)
        except HomeAssistantError:
            for key, generation in generations.items():
                plan = self._plans[key]
                if plan.generation == generation:
                    plan.paused = True
                    self._changed(key)
            raise
        finally:
            self._starting_bedtime = False
            self.bed.occupancy_power.update_timer()

    def _skip(self, side: str, *, upcoming: bool) -> None:
        """An explicit skip before bedtime applies to the upcoming night."""
        plan = self._plans[side]
        assert plan.curve
        now = dt_util.now()
        snapshot = plan.curve.at(now)
        if not upcoming and snapshot.phase == "wake_up":
            return
        next_night = snapshot.night + _DAY
        if snapshot.phase == "wake_up":
            next_night += _DAY
        plan.hold_until = None
        plan.skip_until = plan.curve.phase_time(
            next_night, "bedtime", dt_util.get_default_time_zone()
        )

    async def control(self, side: str, operation: str) -> None:
        """Control the profile independently of the climate entity's power."""
        plan = self._plans[side]
        if self._closed:
            raise _invalid("offline")
        if operation == "stop":
            if plan.enabled:
                plan.enabled = plan.paused = plan.awaiting_report = False
                plan.hold_until = plan.skip_until = None
                self._changed(side)
            return
        if not plan.curve:
            raise _invalid("curve_not_saved")
        if operation != "start" and not plan.enabled:
            raise _invalid("curve_inactive")
        if operation == "skip":
            self._skip(side, upcoming=True)
            self._changed(side)
            return
        if operation == "start" and plan.enabled:
            return  # Repeated switch.turn_on calls must respect holds and skips.
        current = self.bed.data
        if not current:
            raise _invalid("offline")
        if _unsafe(current, side):
            raise _invalid(
                "hub_fault"
                if current.safety_ok is False or current.fault
                else "hub_not_ready"
            )
        if operation == "hold" and not _running(current, side):
            raise _invalid("curve_side_off")
        snapshot = plan.curve.at(dt_util.now())
        active = snapshot.phase != "wake_up"
        if operation == "hold":
            if plan.paused or plan.skipping:
                raise _invalid("curve_paused")
            if not active:
                raise _invalid("curve_inactive")
            plan.hold_until = snapshot.next_phase_at
            self._changed(side)
            return
        if operation not in ("start", "resume"):
            raise ValueError(f"Unknown curve operation: {operation}")
        plan.enabled = True
        plan.paused = plan.awaiting_report = False
        plan.hold_until = plan.skip_until = None
        self._changed(side)
        if active and _running(current, side):
            await self._apply(side, snapshot)

    @callback
    def manual(self, side: str, *, off: bool = False) -> None:
        """Respect manual changes from any climate control."""
        plan = self._plans[side]
        if not plan.curve or not plan.enabled or plan.paused or plan.skipping:
            return
        plan.daytime = None
        if off:
            self._skip(side, upcoming=False)
        else:
            current = plan.curve.at(dt_util.now())
            if current.phase != "wake_up":
                plan.hold_until = current.next_phase_at
        self._changed(side)

    @callback
    def observe(self, previous: Status | None, status: Status) -> None:
        """Inspect transitions only. Normal telemetry never moves a deadline."""
        if self._closed:
            return
        changed = False
        for side, plan in self._plans.items():
            if not plan.enabled or plan.paused or not plan.curve:
                continue
            if (
                plan.awaiting_report
                and not _warning(status)
                and (
                    _incomplete(status, side)
                    or (self.bed.last_uptime is not None and status.uptime_ms is None)
                )
            ):
                continue
            if _unsafe(status, side):
                plan.paused = True
            elif plan.awaiting_report:
                # Resume from now, never replay an overdue start or target. A
                # changed wake-up setpoint cancels Daytime like a manual edit.
                plan.awaiting_report = False
                if plan.daytime:
                    now = dt_util.now()
                    wake = plan.curve.at(now)
                    expected = wake.target - 0.5 if plan.rounded_wake else wake.target
                    target = status.zones[side].target
                    if (
                        plan.daytime.phase_at <= now.astimezone(UTC)
                        or wake.night != plan.daytime.night
                        or target is None
                        or abs(expected - target) > 0.005001
                    ):
                        plan.daytime = None
            elif previous is None:
                # Recompute preserved bedtimes on reconnect, before any delayed
                # timer from the previous session can act on this report.
                pass
            elif (_running(previous, side) or _starting(previous, side)) and not (
                _running(status, side) or _starting(status, side)
            ):
                self._skip(side, upcoming=False)
            elif (
                _running(previous, side) != _running(status, side)
                or _starting(previous, side) != _starting(status, side)
                or (status.system == "SYSTEM_OFF" and previous.system != status.system)
            ):
                # A shared shutdown also invalidates a queued start on an idle side.
                pass
            elif _running(status, side) and not plan.skipping:
                target = status.zones[side].target
                if (
                    target is None
                    or target == previous.zones[side].target
                    or (
                        plan.expected is not None
                        and abs(plan.expected - target) <= 0.005001
                    )
                ):
                    continue
                current = plan.curve.at(dt_util.now())
                if current.phase != "wake_up":
                    plan.hold_until = current.next_phase_at
                else:
                    plan.daytime = None
            else:
                continue
            self._refresh(side, status)
            changed = True
        if changed:
            self._persist()

    async def _apply(self, side: str, snapshot: Snapshot) -> None:
        """The coordinator rechecks these conditions after acquiring the MQTT lock."""
        plan = self._plans[side]
        generation = plan.generation

        def valid(status: Status) -> bool:
            allowed = (
                not self._closed
                and generation == plan.generation
                and dt_util.utcnow() < snapshot.next_at
                and _running(status, side)
                and not _unsafe(status, side)
            )
            if allowed:
                # The lock is now held. Queued changes must not replace the
                # setpoint we are still waiting for the hub to acknowledge.
                plan.expected = snapshot.target
            return allowed

        try:
            await self.bed.set_curve_target(side, snapshot.target, valid)
        except HomeAssistantError:
            if plan.enabled and plan.generation == generation:
                plan.paused = True
                self._changed(side)
            raise
        finally:
            if plan.expected == snapshot.target:
                plan.expected = None
