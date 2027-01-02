"""Event-driven daily profiles. Only the bedtime boundary can start a side."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
from .curve import Curve, Snapshot
from .protocol import Status, format_temperature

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
    held_temperature: float | None = None
    morning_target: float | None = None
    skip_until: datetime | None = None
    daytime: Snapshot | None = None
    rounded_wake: bool = False
    daytime_applied: date | None = None
    stopping: Snapshot | None = None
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
            if self.hold_until:
                saved["hold_until"] = self.hold_until.isoformat()
            if self.held_temperature is not None:
                saved["held_temperature"] = self.held_temperature
            if self.daytime:
                saved["daytime_until"] = self.daytime.phase_at.isoformat()
                if self.rounded_wake:
                    saved["rounded_wake"] = True
                if self.morning_target is not None:
                    saved["morning_target"] = self.morning_target
            elif self.daytime_applied:
                saved["daytime_applied"] = self.daytime_applied.isoformat()
        return saved

    def period(self, now: datetime) -> Snapshot:
        """Return the current target and next named point, including Daytime.

        The clock alone cannot tell whether the bed emptied early. Once that
        happens, Daytime replaces any remaining morning points until the
        first afternoon point, even if the bed is switched back on.
        """
        assert self.curve
        current = self.curve.at(now)
        if not current.after_wake or current.point_index > self.curve.daytime_index:
            return current
        if self.daytime:
            if current.next_phase_at < self.daytime.phase_at:
                return current
            return replace(
                current,
                next_phase_at=self.daytime.phase_at,
                next_phase_target=self.daytime.target,
            )
        daytime = self.curve.daytime(current, now.tzinfo)
        if not daytime:
            return current
        if (
            self.daytime_applied == current.night
            or now.astimezone(UTC) >= daytime.phase_at
        ):
            return daytime
        # Wake-up was missed or cancelled. Don't revive its conditional
        # shutoff or schedule a hold to expire at a skipped morning point.
        return replace(
            current,
            next_phase_at=daytime.next_phase_at,
            next_phase_target=daytime.next_phase_target,
        )

    def hold(
        self, target: float | None, *, until_cancelled: bool | None = None
    ) -> None:
        """Changing temperature preserves the selected duration on this side."""
        if until_cancelled is None:
            until_cancelled = self.held_temperature is not None
        if until_cancelled:
            if target is None:
                raise _invalid("hub_not_ready")
            self.held_temperature = target
            self.hold_until = None
        else:
            self.held_temperature = None
            self.hold_until = (
                self.skip_until
                if self.skipping
                else self.period(dt_util.now()).next_phase_at
            )
        if self.daytime:
            self.morning_target = target

    @property
    def skipping(self) -> bool:
        # A manual request can arrive at the deadline before the timer runs.
        return self.skip_until is not None and dt_util.utcnow() < self.skip_until

    def invalidate(self) -> None:
        """Invalidate timer callbacks and writes still waiting on the bed lock."""
        self.generation += 1
        self.stopping = None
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
        self._starting_bedtime: set[str] = set()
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
            saved = overrides.intersection(item)
            # A temperature override is independent of the power schedule.
            # During a manual night shutoff the next eligible point is Bedtime.
            if len(saved - {"hold_until"}) > 1:
                raise ValueError("Conflicting power overrides")
            if "held_temperature" in item:
                if "hold_until" in saved:
                    raise ValueError("Conflicting hold durations")
                plan.held_temperature = float(
                    format_temperature(item["held_temperature"])
                )
            plan.hold_until = _deadline(item, "hold_until")
            plan.skip_until = _deadline(item, "skip_until")
            if (
                plan.skip_until
                and plan.hold_until
                and plan.skip_until != plan.hold_until
            ):
                raise ValueError("Hold must end at the next eligible point")
            if latest := _deadline(item, "daytime_until"):
                now = dt_util.now()
                daytime = curve.daytime(curve.at(now), now.tzinfo)
                if daytime and daytime.phase_at == latest:
                    plan.daytime = daytime
                    if plan.hold_until or "morning_target" in item:
                        # A held ramp or a missed custom point can leave the
                        # actual setpoint behind the current scheduled target.
                        plan.morning_target = float(
                            format_temperature(item.get("morning_target"))
                        )
                    # The hub still has the old Wake-up target. Remember that
                    # for this pending morning only, even over another reload.
                    wake = points[curve.wake_index]["temperature"]
                    plan.rounded_wake = curve.unit == "°C" and (
                        wake % 1 == 0.5 or item.get("rounded_wake") is True
                    )
            if "daytime_applied" in item:
                plan.daytime_applied = date.fromisoformat(item["daytime_applied"])
        except ValueError, TypeError, OverflowError:
            # Keep a valid profile editable even if its override is corrupt.
            _LOGGER.warning("Pausing a curve with invalid saved override data")
            return _Plan(curve=curve, revision=revision, enabled=True, paused=True)
        plan.paused = False
        plan.awaiting_report = True
        return plan

    def _persist(self, *, closing: bool = False) -> None:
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
        elif closing:
            self._save_options(dict(self.entry.options))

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

    def reserves_power(self, side: str, commands: int = 1) -> bool:
        """Protect the scheduled zone, including time to confirm each command."""
        view = self._views[side]
        window = timedelta(seconds=commands * (PUBLISH_TIMEOUT + COMMAND_TIMEOUT))
        return (
            side in self._starting_bedtime
            # A custom point after Wake-up keeps the curve active, but no
            # longer reserves power against a confirmed departure.
            or (view.attributes["active"] and not view.attributes["daytime_pending"])
            or view.attributes["status"] == "starting"
            or (
                view.attributes["next_action"] == "on"
                and view.next_at is not None
                and view.next_at <= dt_util.utcnow() + window
            )
        )

    @callback
    def close(self) -> None:
        """Retire listeners and in-flight work without pausing the saved schedules."""
        status = self.bed.last_status
        for side, plan in self._plans.items():
            plan.invalidate()
            if (
                plan.daytime
                and plan.curve
                and plan.curve.wake_index + 1 < plan.curve.daytime_index
                and plan.expected is None
                and not plan.awaiting_report
                and status
                and _running(status, side)
            ):
                # Remember the last confirmed target only on shutdown. A
                # missed morning change must not look like a manual override.
                plan.morning_target = status.zones[side].target
        self._persist(closing=True)
        self._closed = True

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
                plan.daytime = plan.hold_until = None
                self._refresh(side)
            view = self._views[side]
            if (
                preserve_bedtimes
                and not view.attributes["active"]
                and view.attributes["status"]
                in {"scheduled", "waiting", "skipped", "hold"}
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
        # bedtime across midnight must not restart a manually stopped side early.
        now = dt_util.now()
        utc = now.astimezone(UTC)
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
                plan.rounded_wake = (
                    curve.unit == plan.curve.unit
                    and curve.points[curve.wake_index].temperature
                    == plan.curve.points[plan.curve.wake_index].temperature
                )
        plan.curve = curve
        if plan.hold_until and plan.hold_until > utc:
            plan.hold_until = (
                plan.skip_until if plan.skipping else plan.period(now).next_phase_at
            )
        plan.revision += 1
        self._changed(side)

    def _changed(self, side: str) -> None:
        self._refresh(side)
        self._persist()
        self.bed.occupancy_power.update_timer(side)
        self.bed.async_update_listeners()

    @staticmethod
    def _active(plan: _Plan, snapshot: Snapshot) -> bool:
        """After Wake-up only an armed morning may run extra points."""
        return not snapshot.after_wake or (
            plan.daytime is not None and snapshot.next_phase_at < plan.daytime.phase_at
        )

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
        snapshot = plan.period(now) if plan.curve and plan.enabled else None
        if not snapshot or not snapshot.after_wake:
            plan.daytime = None
            plan.daytime_applied = None
        elif snapshot.night != plan.daytime_applied:
            plan.daytime_applied = None
        running = _running(status or self.bed.last_status, side)
        active = bool(
            running
            and snapshot
            and not plan.skip_until
            and self._active(plan, snapshot)
        )
        indefinite = plan.held_temperature is not None
        when: datetime | None = None
        target: float | None = None
        action = None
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
            state = "hold" if indefinite or plan.hold_until else "skipped"
            when = plan.skip_until
            target = (
                plan.held_temperature
                if indefinite
                else plan.curve.at(dt_util.as_local(when)).target
            )
            action = "on"
        elif _starting(status or self.bed.last_status, side):
            # Wait for SYSTEM_ON before scheduling adjustments. Losing contact
            # during startup interrupts this night, even before the first step.
            state = "starting"
        elif indefinite:
            state = "hold"
            # Only power events matter until the user releases the hold.
            # Wake-up arms the empty-bed condition without changing the target.
            if plan.daytime:
                when, action = plan.daytime.phase_at, "off"
            elif running and not snapshot.after_wake:
                when = plan.curve.phase_time(snapshot.night, "wake_up", now.tzinfo)
            else:
                when = plan.curve.phase_time(
                    snapshot.night + _DAY, "bedtime", now.tzinfo
                )
                action, target = "on", plan.held_temperature
        elif plan.hold_until:
            state = "hold"
            when = plan.hold_until
            if plan.daytime and when == plan.daytime.phase_at:
                action = "off"
            else:
                event = plan.curve.at(dt_util.as_local(when))
                target = event.target
                action = "on" if event.night != snapshot.night else "temperature"
        elif not running:
            # Enabling or resuming mid-night never starts a side immediately.
            state = "scheduled"
        elif not active:
            state = "waiting"
            if plan.daytime:
                when, action = plan.daytime.phase_at, "off"
        else:
            state = "following"
            when, target = snapshot.next_at, snapshot.next_target
            action = "temperature"
        if state in {"scheduled", "waiting"} and when is None:
            # Morning points require an observed Wake-up. Points beyond the
            # shutoff deadline are independent, even if the side stays off.
            assert plan.curve and snapshot
            event = plan.curve.next_idle(now)
            when, target = event.phase_at, event.target
            action = "temperature" if event.night == snapshot.night else "on"
        if state not in {"waiting", "following", "hold", "reconnecting"}:
            plan.daytime = None
        if state not in {"waiting", "scheduled", "hold", "starting", "reconnecting"}:
            plan.daytime_applied = None
        if plan.daytime is None:
            plan.rounded_wake = False
        if not plan.daytime or (not plan.hold_until and not plan.awaiting_report):
            plan.morning_target = None
        if when and when.microsecond:
            # Keep the timer and whole-second timestamp sensor aligned without
            # applying a gradual step before the new level takes effect.
            when = when.replace(microsecond=0) + timedelta(seconds=1)
            assert plan.curve
            target = plan.curve.at(dt_util.as_local(when)).target
        show_phase = state in {"following", "waiting", "hold"}
        phase = snapshot.phase if snapshot and show_phase else "none"
        index = snapshot.point_index if snapshot and show_phase else None
        if state == "hold" and indefinite:
            # Skipped temperature points don't tick. Don't leave an old
            # point selected in the editor while the power schedule runs.
            phase, index = "hold", None
        elif state in {"waiting", "scheduled"} and not plan.daytime:
            assert plan.curve and snapshot
            if snapshot.point_index > plan.curve.daytime_index:
                phase, index = snapshot.phase, snapshot.point_index
            elif plan.daytime_applied:
                phase, index = "daytime", plan.curve.daytime_index
            elif state == "waiting":
                phase, index = "wake_up", plan.curve.wake_index
        self._views[side] = CurveView(
            enabled=plan.enabled,
            phase=phase,
            next_at=when,
            attributes={
                "curve": plan.curve.as_dict() if plan.curve else None,
                "revision": plan.revision,
                "starts_at_bedtime": True,
                "status": state,
                "active": active and show_phase,
                "hold_until_cancelled": indefinite,
                "daytime_pending": show_phase and plan.daytime is not None,
                "phase_name": snapshot.phase_name
                if snapshot and phase == "custom"
                else None,
                "point_index": index,
                "next_action": action,
                "planned_temperature": (
                    snapshot.target
                    if snapshot
                    and show_phase
                    and not indefinite
                    and (active or state == "hold")
                    else None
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
            now = dt_util.now()
            utc = now.astimezone(UTC)
            assert plan.curve
            if plan.daytime and utc >= plan.daytime.phase_at:
                self._finish_daytime(side)
                return
            # No catch-up after sleep or a large wall-clock jump.
            if not timedelta() <= utc - due < _MAX_LAG:
                self._changed(side)
                return
            current = plan.curve.at(now)
            # Capture what this timer represents before refreshing the view
            # for the next point. A temperature timer can never start a side.
            action = self._views[side].attributes["next_action"]
            after_daytime = current.point_index > plan.curve.daytime_index
            if current.after_wake and plan.daytime is None:
                # Only crossing Wake-up can arm the conditional morning.
                # A DST gap can place a later point at that same instant.
                wake = plan.curve.phase_time(current.night, "wake_up", now.tzinfo)
                if due <= wake and _running(self.bed.data, side):
                    plan.daytime = plan.curve.daytime(current, now.tzinfo)
                elif not after_daytime and not (plan.hold_until == due and due == wake):
                    self._changed(side)
                    return
            if plan.daytime and (
                self.bed.presence == "empty" or plan.daytime.phase_at <= utc
            ):
                self._finish_daytime(side)
                return
            # A legacy half-degree only describes the original Wake-up target.
            plan.rounded_wake = False
            self._changed(side)
            if plan.paused or plan.skip_until or plan.hold_until:
                return
            if plan.held_temperature is not None and (
                action != "on" or _running(self.bed.data, side)
            ):
                return
            try:
                if _running(self.bed.data, side):
                    await self._apply(side, current)
                elif (
                    action == "temperature"
                    and self.bed.data
                    and self.bed.data.is_off(side)
                ):
                    # A SET would enable this zone. Save the target locally
                    # like a manual adjustment on a powered-off climate entity.
                    self.bed.temperatures.save(side, current.target)
                elif (
                    self.bed.data
                    and action == "on"
                    and not current.after_wake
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
                and plan.stopping is None
                and not plan.awaiting_report
                and self.bed.presence == "empty"
            ):
                self._finish_daytime(side)

    @contextmanager
    def occupancy_shutoff(self, side: str) -> Iterator[None]:
        """A confirmed morning auto-off also saves that side's Daytime target."""
        plan = self._plans[side]
        daytime = plan.daytime
        if daytime is not None:
            # The deadline or a morning point can fall between CLEAR and its
            # confirmation. Give this request sole ownership of the stop.
            plan.invalidate()
            plan.stopping = daytime
        try:
            yield
        finally:
            if daytime is not None and plan.stopping is daytime:
                # Confirmation and edits refresh the plan. A failed CLEAR
                # instead leaves the original schedule and its deadline intact.
                plan.stopping = None
                if due := self._views[side].next_at:
                    self._schedule(side, plan.generation, due)

    def _finish_daytime(self, side: str) -> None:
        """Claim the point once, cancelling its other trigger before yielding."""
        plan = self._plans[side]
        daytime = plan.daytime
        assert daytime and plan.curve
        if dt_util.utcnow() >= daytime.phase_at:
            # In a skipped hour a later point can coincide with the deadline.
            # Keep the shutoff and save the last target on confirmation.
            latest = plan.curve.at(dt_util.as_local(daytime.phase_at))
            if latest.point_index > daytime.point_index:
                daytime = replace(daytime, target=latest.target)
        plan.daytime = None
        plan.hold_until = None
        self.bed.occupancy_power.reset(side=side)
        self._changed(side)
        generation = plan.generation
        expires = min(daytime.phase_at + _MAX_LAG, daytime.next_at)

        def valid(status: Status) -> bool:
            if (
                self._closed
                or generation != plan.generation
                or dt_util.utcnow() >= expires
                or not _running(status, side)
                or _unsafe(status, side)
            ):
                return False
            # Mark the stop under the command lock. Only a subsequent live
            # report can commit the next-start target, even across a retry.
            plan.stopping = daytime
            return True

        async def stop() -> None:
            if self._closed or generation != plan.generation:
                return
            try:
                await self.bed.stop_curve_side(side, valid)
            except HomeAssistantError as err:
                if generation == plan.generation:
                    plan.paused = True
                    self._changed(side)
                _LOGGER.warning("Could not stop %s at Daytime: %s", side, err)
            finally:
                # An expired retry must not claim an unrelated later shutdown.
                if plan.stopping is daytime:
                    plan.stopping = None

        self.bed.hass.async_create_task(stop(), f"Orion {side} daytime stop")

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
                not snapshot.after_wake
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
                plan = self._plans[key]
                assert plan.curve
                values[key] = (
                    plan.held_temperature
                    if plan.held_temperature is not None
                    else plan.curve.at(now).target
                )
            return values

        self._starting_bedtime.update(starts)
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
            self._starting_bedtime.difference_update(starts)
            for key in starts:
                self.bed.occupancy_power.update_timer(key)

    def _end_night(self, side: str) -> None:
        """Respect a shutoff until the next Bedtime, leaving daytime starts armed."""
        plan = self._plans[side]
        assert plan.curve
        snapshot = plan.curve.at(dt_util.now())
        if snapshot.after_wake:
            if plan.daytime:
                plan.hold_until = None
                plan.daytime = None
            return
        if plan.skipping:
            return
        plan.hold_until = None
        plan.skip_until = plan.curve.phase_time(
            snapshot.night + _DAY, "bedtime", dt_util.get_default_time_zone()
        )

    async def control(
        self, side: str, operation: str, *, until_cancelled: bool = False
    ) -> None:
        """Control the profile independently of the climate entity's power."""
        plan = self._plans[side]
        if self._closed:
            raise _invalid("offline")
        if operation == "stop":
            if plan.enabled:
                plan.enabled = plan.paused = plan.awaiting_report = False
                plan.hold_until = plan.skip_until = None
                plan.held_temperature = None
                self._changed(side)
            return
        if not plan.curve:
            raise _invalid("curve_not_saved")
        if operation != "start" and not plan.enabled:
            raise _invalid("curve_inactive")
        if operation == "start" and plan.enabled:
            return  # Repeated switch.turn_on calls must respect holds and shutoffs.
        current = self.bed.data
        if not current:
            raise _invalid("offline")
        if _unsafe(current, side):
            raise _invalid(
                "hub_fault"
                if current.safety_ok is False or current.fault
                else "hub_not_ready"
            )
        if operation == "hold":
            if plan.paused or (
                plan.skipping and plan.held_temperature is None and not plan.hold_until
            ):
                raise _invalid("curve_paused")
            if not _running(current, side) and not current.is_off(side):
                raise _invalid("hub_not_ready")
            plan.hold(
                self.bed.temperatures.target(current, side),
                until_cancelled=until_cancelled,
            )
            self._changed(side)
            return
        if operation not in ("start", "resume"):
            raise ValueError(f"Unknown curve operation: {operation}")
        now = dt_util.now()
        snapshot = plan.period(now)
        held = plan.held_temperature is not None or bool(
            plan.hold_until and plan.hold_until > now.astimezone(UTC)
        )
        if held and current.is_off(side):
            # Resume is temperature-only. SET would power an idle side.
            self.bed.temperatures.save(side, snapshot.target)
        plan.enabled = True
        plan.paused = plan.awaiting_report = False
        plan.hold_until = plan.skip_until = None
        plan.held_temperature = None
        self._changed(side)
        if (held or self._active(plan, snapshot)) and _running(current, side):
            await self._apply(side, snapshot)

    @callback
    def preparing_adjustment(self, side: str) -> None:
        """Retire queued writes. Only a confirmed change can start a hold."""
        plan = self._plans[side]
        if plan.enabled and not plan.paused and not plan.skipping:
            self._refresh(side)

    @callback
    def manual(self, side: str, *, off: bool = False) -> None:
        """Record a saved or confirmed target, or a manual shutoff."""
        plan = self._plans[side]
        if (
            not plan.curve
            or not plan.enabled
            or plan.paused
            or (plan.skipping and plan.held_temperature is None)
        ):
            return
        if off:
            self._end_night(side)
        else:
            status = self.bed.last_status
            plan.hold(self.bed.temperatures.target(status, side) if status else None)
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
                # Resume from now, never replay an overdue command. Only keep
                # a morning shutoff if the last confirmed target still matches.
                plan.awaiting_report = False
                if plan.daytime:
                    now = dt_util.now()
                    wake = plan.curve.at(now)
                    expected = wake.target - 0.5 if plan.rounded_wake else wake.target
                    if plan.held_temperature is not None:
                        expected = plan.held_temperature
                    elif plan.morning_target is not None:
                        expected = plan.morning_target
                    if (
                        not _running(status, side)
                        or plan.daytime.phase_at <= now.astimezone(UTC)
                        or wake.night != plan.daytime.night
                        or not status.zones[side].matches_target(expected)
                    ):
                        plan.daytime = None
                        plan.hold_until = None
            elif plan.stopping and status.zones[side].enabled is False:
                # Stage the Daytime value in the same update that confirms OFF.
                # No SET is sent until the next manual or occupancy start.
                self.bed.temperatures.remember(
                    side,
                    plan.held_temperature
                    if plan.held_temperature is not None
                    else plan.stopping.target,
                )
                plan.daytime_applied = plan.stopping.night
                plan.daytime = None
                plan.hold_until = None
            elif previous is None:
                # Recompute preserved bedtimes on reconnect, before any delayed
                # timer from the previous session can act on this report.
                pass
            elif (_running(previous, side) or _starting(previous, side)) and not (
                _running(status, side) or _starting(status, side)
            ):
                self._end_night(side)
            elif (
                _running(previous, side) != _running(status, side)
                or _starting(previous, side) != _starting(status, side)
                or (status.system == "SYSTEM_OFF" and previous.system != status.system)
            ):
                # A shared shutdown also invalidates a queued start on an idle side.
                pass
            elif _running(status, side) and (
                not plan.skipping or plan.held_temperature is not None
            ):
                target = status.zones[side].target
                if (
                    target is None
                    or target == previous.zones[side].target
                    or (
                        plan.expected is not None
                        and status.zones[side].matches_target(plan.expected)
                    )
                ):
                    continue
                plan.hold(target)
            else:
                continue
            if plan.held_temperature is not None and not plan.paused:
                # Never send a SET to restore a hold on startup. Preserve the
                # choice locally while off and trust live changes while on.
                if (
                    status.is_off(side)
                    and not plan.stopping
                    and (previous is None or not previous.is_off(side))
                ):
                    self.bed.temperatures.remember(side, plan.held_temperature)
                elif _running(status, side):
                    plan.held_temperature = status.zones[side].target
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
                and (not plan.daytime or dt_util.utcnow() < plan.daytime.phase_at)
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
