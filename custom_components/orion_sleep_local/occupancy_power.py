"""One Follow occupancy switch with independent power transitions per zone."""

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
    CONF_SWAP_SLEEP_SENSORS,
    DEFAULT_AUTO_OFF_DELAY,
    SIDES,
)
from .sleep import Presence

if TYPE_CHECKING:
    from .coordinator import OrionCoordinator

_LOGGER = logging.getLogger(__name__)


def _settings(entry: ConfigEntry) -> tuple[bool, int, bool]:
    options = entry.options
    delay = options.get(CONF_AUTO_OFF_DELAY, DEFAULT_AUTO_OFF_DELAY)
    swapped = options.get(CONF_SWAP_SLEEP_SENSORS) is True
    if type(delay) is not int or delay < 1:
        return False, DEFAULT_AUTO_OFF_DELAY, swapped
    return options.get(CONF_FOLLOW_OCCUPANCY) is True, delay, swapped


class OccupancyPower:
    """Share the setting and delay, never the occupancy history or timers."""

    def __init__(self, bed: OrionCoordinator, entry: ConfigEntry) -> None:
        self.bed = bed
        self.entry = entry
        self._settings = _settings(entry)
        self._zones = {side: _ZonePower(self, side) for side in SIDES}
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
        """A sensor remap establishes new baselines without simulating movement."""
        settings = _settings(self.entry)
        if self._settings != settings:
            self._settings = settings
            self.reset()
            self.bed.async_update_listeners()

    @callback
    def reset(self, _event: Event | None = None, *, side: str | None = None) -> None:
        """Invalidate pending work, including requests waiting for the MQTT lock."""
        if side is not None:
            self._zones[side].reset()
            return
        for zone in self._zones.values():
            zone.reset()

    def observe(self) -> None:
        """Inspect every pushed sample, even during arrival confirmation."""
        if self.enabled and not self.bed.hass.is_stopping:
            for zone in self._zones.values():
                zone.observe()

    def update_timer(self, side: str) -> None:
        """Recheck a departure when this side's schedule changes."""
        self._zones[side].update_timer()

    def current(self) -> bool:
        """An options update can precede its listener by an event-loop turn."""
        return (
            self.enabled
            and not self.bed.hass.is_stopping
            and self._settings == _settings(self.entry)
        )


class _ZonePower:
    """Follow the pillow above a single climate zone."""

    def __init__(self, control: OccupancyPower, side: str) -> None:
        self.control = control
        self.bed = control.bed
        self.side = side
        self._previous: Presence = "unknown"
        self._generation = 0
        self._starting: int | None = None
        self._departed = False
        self._timer: Callable[[], None] | None = None

    @property
    def presence(self) -> Presence:
        return self.bed.zone_presence(self.side)

    def reset(self) -> None:
        self._previous = self.presence
        self._starting = None
        self._departed = False
        self._cancel()

    def _cancel(self) -> None:
        self._generation += 1
        if self._timer:
            self._timer()
            self._timer = None

    def observe(self) -> None:
        state = self.presence
        previous = self._previous
        if state == "arriving":
            # A short pulse interrupts the empty period. A new full delay can
            # start if this pad clears again before occupancy is confirmed.
            if self._timer:
                self._cancel()
            return
        if state != previous:
            self._cancel()
            self._previous = state
            self._departed = (
                previous == "occupied"
                and state == "empty"
                and (self.bed.running(self.side) or self._starting is not None)
            )
            # A CLEAR may already be on the wire. Check power under the lock,
            # once the hub has had a chance to confirm the previous request.
            if previous == "empty" and state == "occupied":
                self.bed.hass.async_create_task(
                    self._apply(True, self._generation),
                    f"Orion {self.side} occupancy start",
                )
        if self._departed:
            self.update_timer()

    def update_timer(self) -> None:
        """Wait for this side's schedule and a continuous empty interval."""
        if not self._departed:
            return
        if not self.bed.running(self.side) and self._starting is None:
            self.reset()
            return
        if self.bed.curves.reserves_power(self.side) or self.presence != "empty":
            if self._timer:
                self._cancel()
            return
        if self._timer:
            return
        generation = self._generation

        async def fire(_when: datetime) -> None:
            if generation != self._generation:
                return
            if self.bed.curves.reserves_power(self.side):
                self._timer = None
                return
            try:
                await self._apply(False, generation)
            finally:
                if generation == self._generation:
                    self._timer = None
                    self._departed = False

        self._timer = async_call_later(self.bed.hass, self.control.delay, fire)

    def can_undo_start(self) -> bool:
        """A departure canceled SET before SYSTEM ON, with no user override."""
        return (
            self._starting is not None
            and self.control.current()
            and self.presence == "empty"
        )

    async def _apply(self, enabled: bool, generation: int) -> None:
        def valid() -> bool:
            return (
                generation == self._generation
                and self.control.current()
                and self.presence == ("occupied" if enabled else "empty")
                and not self.bed.curves.reserves_power(self.side)
            )

        if not valid():
            return
        if enabled:
            self._starting = generation
        try:
            await self.bed.set_occupancy_power(
                self.side, enabled, valid, self.can_undo_start
            )
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Could not apply %s occupancy power change: %s", self.side, err
            )
        finally:
            if self._starting == generation:
                self._starting = None
                self.update_timer()
