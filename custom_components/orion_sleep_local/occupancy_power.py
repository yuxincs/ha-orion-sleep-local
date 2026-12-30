"""Whole-bed power changes triggered by live occupancy transitions."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_AUTO_OFF_DELAY,
    CONF_FOLLOW_OCCUPANCY,
    DEFAULT_AUTO_OFF_DELAY,
)
from .sleep import Presence

if TYPE_CHECKING:
    from .coordinator import OrionCoordinator

_LOGGER = logging.getLogger(__name__)


def _settings(entry: ConfigEntry) -> tuple[bool, int]:
    options = entry.options
    delay = options.get(CONF_AUTO_OFF_DELAY, DEFAULT_AUTO_OFF_DELAY)
    if type(delay) is not int or delay < 1:
        return False, DEFAULT_AUTO_OFF_DELAY
    return options.get(CONF_FOLLOW_OCCUPANCY) is True, delay


class OccupancyPower:
    """A single one-shot shutoff timer per bed. Never infer an arrival at setup."""

    def __init__(self, bed: OrionCoordinator, entry: ConfigEntry) -> None:
        self.bed = bed
        self.entry = entry
        self._settings = _settings(entry)
        self._previous: Presence = "unknown"
        self._generation = 0
        self._starting: int | None = None
        self._departed = False
        self._timer: Callable[[], None] | None = None
        entry.async_on_unload(
            bed.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.reset)
        )

    @property
    def enabled(self) -> bool:
        return self._settings[0]

    @property
    def delay(self) -> int:
        return self._settings[1]

    @callback
    def set_enabled(self, enabled: bool) -> None:
        """Change the local switch immediately, without issuing a power command."""
        if enabled == self.enabled:
            return
        self.bed.hass.config_entries.async_update_entry(
            self.entry, options={**self.entry.options, CONF_FOLLOW_OCCUPANCY: enabled}
        )
        self.configure()

    def configure(self) -> None:
        """Unrelated options, including saved curves, leave the timer alone."""
        settings = _settings(self.entry)
        if self._settings != settings:
            self._settings = settings
            self.reset()
            self.bed.async_update_listeners()

    @callback
    def reset(self, _event: Event | None = None) -> None:
        """Invalidate pending work, including requests waiting for the MQTT lock."""
        self._previous = self.bed.presence
        self._starting = None
        self._departed = False
        self._cancel()

    def _cancel(self) -> None:
        self._generation += 1
        if self._timer:
            self._timer()
            self._timer = None

    def observe(self) -> None:
        """Inspect each pushed sample, including unconfirmed signs of a return."""
        if not self.enabled or self.bed.hass.is_stopping:
            return
        state = self.bed.presence
        previous = self._previous
        if state == "arriving":
            # A short pulse interrupts the empty period. A new full delay can
            # start if the pads clear again before occupancy is confirmed.
            if self._timer:
                self._cancel()
            return
        if state != previous:
            self._cancel()
            self._previous = state
            self._departed = (
                previous == "occupied"
                and state == "empty"
                and (self.bed.running or self._starting is not None)
            )
            # A CLEAR may already be on the wire. Check power under the lock,
            # once the hub has had a chance to confirm the previous request.
            if previous == "empty" and state == "occupied":
                self.bed.hass.async_create_task(
                    self._apply(True, self._generation), "Orion occupancy start"
                )
        if self._departed:
            self.update_timer()

    def update_timer(self) -> None:
        """An active night protects both sides until the last wake-up."""
        if not self._departed:
            return
        if not self.bed.running and self._starting is None:
            self.reset()
            return
        if self.bed.curves.reserves_power() or self.bed.presence != "empty":
            if self._timer:
                self._cancel()
            return
        if self._timer:
            return
        generation = self._generation

        async def fire(_when: datetime) -> None:
            if generation != self._generation:
                return
            if self.bed.curves.reserves_power():
                self._timer = None
                return
            try:
                await self._apply(False, generation)
            finally:
                if generation == self._generation:
                    self._timer = None
                    self._departed = False

        self._timer = async_call_later(self.bed.hass, self.delay, fire)

    def can_undo_start(self) -> bool:
        """A departure canceled SET before SYSTEM ON, with no user override."""
        return (
            self._starting is not None
            and not self.bed.hass.is_stopping
            and self._settings == _settings(self.entry)
            and self.bed.presence == "empty"
        )

    async def _apply(self, enabled: bool, generation: int) -> None:
        def valid() -> bool:
            return (
                generation == self._generation
                and not self.bed.hass.is_stopping
                and self._settings == _settings(self.entry)
                and self.bed.presence == ("occupied" if enabled else "empty")
                and not self.bed.curves.reserves_power()
            )

        if not valid():
            return
        if enabled:
            self._starting = generation
        try:
            await self.bed.set_occupancy_power(enabled, valid)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not apply occupancy power change: %s", err)
        finally:
            if self._starting == generation:
                self._starting = None
                self.update_timer()
