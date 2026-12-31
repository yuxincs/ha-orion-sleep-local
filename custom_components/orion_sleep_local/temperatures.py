"""Keep next-start choices separate from live targets and in-flight commands."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import DOMAIN, SIDES
from .protocol import Status, format_temperature

if TYPE_CHECKING:
    from .coordinator import OrionCoordinator

_OPTIONS = "next_start_temperatures_c"


def _stored_value(target: float) -> float:
    """Keep whole Celsius targets integral and respect the hub's wire precision."""
    value = float(format_temperature(target))
    return int(value) if value.is_integer() else value


@dataclass(slots=True)
class _Request:
    """A requested setpoint is never a substitute for an enabled hub reading."""

    temperature: float
    failed: bool = False


class Temperatures:
    """Store next-start choices. The hub owns the target once on."""

    def __init__(self, bed: OrionCoordinator, entry: ConfigEntry) -> None:
        self.bed = bed
        self.entry = entry
        self._requests: dict[str, _Request] = {}
        self._saved: dict[str, float] = {}
        saved = entry.options.get(_OPTIONS)
        if isinstance(saved, dict):
            for side in SIDES:
                if side in saved:
                    try:
                        self._saved[side] = _stored_value(saved[side])
                    except ValueError:
                        continue

    def _persist(self) -> None:
        options = dict(self.entry.options)
        if self._saved:
            options[_OPTIONS] = dict(self._saved)
        else:
            options.pop(_OPTIONS, None)
        if options != self.entry.options:
            self.bed.hass.config_entries.async_update_entry(self.entry, options=options)

    def save(self, side: str, target: float) -> None:
        """Store an off-side target without sending a command to the hub."""
        if (request := self._requests.get(side)) and not request.failed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="state_changed"
            )
        try:
            self.remember(side, target)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_target"
            ) from err
        self.bed.async_update_listeners()

    def remember(self, side: str, target: float) -> None:
        """Record an off-side choice before the next state update."""
        self._saved[side] = _stored_value(target)
        self._requests.pop(side, None)
        self._persist()

    def target(self, status: Status, side: str) -> float | None:
        """Use the next-start choice only when the side is actually off."""
        if status.is_off(side) and side in self._saved:
            return self._saved[side]
        return status.zones[side].target

    def attributes(self, status: Status, side: str) -> dict[str, str | float]:
        if request := self._requests.get(side):
            if request.failed:
                return {"target_status": "failed"}
            return {
                "target_status": "pending",
                "pending_temperature_c": request.temperature,
            }
        if status.is_off(side) and side in self._saved:
            return {"target_status": "saved"}
        return {"target_status": "reported"}

    def observe(self, status: Status) -> bool:
        """A SET alone can enable a zone while the system is still off."""
        if (not self._saved and not self._requests) or status.system not in (
            "PENDING_ON",
            "SYSTEM_ON",
        ):
            return False
        consumed = confirmed = False
        for side, zone in status.zones.items():
            if not zone.enabled or zone.target is None:
                continue
            if self._saved.pop(side, None) is not None:
                consumed = True
            # A late confirmation can arrive after the caller timed out.
            request = self._requests.get(side)
            if request and request.failed and zone.matches_target(request.temperature):
                del self._requests[side]
                confirmed = True
        if consumed:
            self._persist()
        return consumed or confirmed

    def cleared(self, sides: tuple[str, ...]) -> None:
        """A confirmed manual stop also dismisses an earlier target error."""
        changed = False
        for side in sides:
            if (request := self._requests.get(side)) and request.failed:
                del self._requests[side]
                changed = True
        if changed:
            self.bed.async_update_listeners()

    @contextmanager
    def request(self) -> Iterator[Callable[[dict[str, str]], None]]:
        """Keep a single pending indication across retries and shared startup."""
        mine: dict[str, _Request] = {}

        def pending(values: dict[str, str]) -> None:
            for side, value in values.items():
                mine[side] = self._requests[side] = _Request(float(value))
            self.bed.async_update_listeners()

        failed = False
        try:
            yield pending
        except HomeAssistantError as err:
            failed = err.translation_key != "state_changed"
            raise
        finally:
            for side, request in mine.items():
                # A newer command can supersede one waiting for a reconnect.
                if self._requests.get(side) is request:
                    if failed:
                        request.failed = True
                    else:
                        del self._requests[side]
            if mine:
                self.bed.async_update_listeners()
