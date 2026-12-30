"""One push stream, sensor timers and command queue per Orion hub."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Collection
from contextlib import asynccontextmanager

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .broker import Broker
from .const import (
    COMMAND_TIMEOUT,
    CONF_SERIAL,
    CONF_SWAP_SLEEP_SENSORS,
    DOMAIN,
    SIDES,
    STATUS_TIMEOUT,
)
from .curve_manager import CurveManager
from .occupancy_power import OccupancyPower
from .protocol import Status, format_temperature
from .sleep import Presence, SleepSensors

_LOGGER = logging.getLogger(__name__)
type OrionConfigEntry = ConfigEntry[OrionCoordinator]
type Confirmation = Callable[[Status], bool]


class OrionCoordinator(DataUpdateCoordinator[Status | None]):
    """Home Assistant state follows live telemetry, including after a command."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, config_entry=entry)
        self.serial: str = entry.data[CONF_SERIAL]
        self.device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, self.serial)},
            name=entry.title,
            manufacturer="Orion Sleep",
            model="Sleep System",
            serial_number=self.serial,
        )
        self.broker = Broker(hass, entry.data)
        self._sleep = SleepSensors()
        self.readings = self._sleep.readings
        self._deadline = 0.0
        self._last_uptime: int | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._lock = asyncio.Lock()
        self._generation = 0
        self._pending: tuple[Confirmation, asyncio.Future[bool]] | None = None
        self.curves = CurveManager(self, entry)
        self.occupancy_power = OccupancyPower(self, entry)
        entry.async_on_unload(entry.add_update_listener(self._options_updated))

    @property
    def presence(self) -> Presence:
        return self._sleep.presence(self.hass.loop.time())

    @property
    def running(self) -> bool:
        return bool(
            self.data
            and self.data.system in ("SYSTEM_ON", "PENDING_ON")
            and any(self.data.zones[side].enabled is True for side in SIDES)
        )

    def _sync_readings(self) -> bool:
        """Assign complete readings after filtering in the original sensor order."""
        assert self.config_entry is not None
        readings = self._sleep.readings
        if self.config_entry.options.get(CONF_SWAP_SLEEP_SENSORS, False):
            readings = {"left": readings["right"], "right": readings["left"]}
        if readings == self.readings:
            return False
        self.readings = readings
        return True

    async def _options_updated(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Apply options live. Saving a curve must not reset a running timer."""
        self.occupancy_power.configure()
        if self._sync_readings():
            self.async_update_listeners()

    async def _async_update_data(self) -> Status | None:
        """There is no polling command. A manual refresh uses the latest report."""
        return self.data

    @callback
    def receive(self, status: Status) -> None:
        if status.serial != self.serial:
            return
        now = self.hass.loop.time()
        previous = self.data
        # Remember the clock across gaps so a reboot also disarms future starts.
        restarted = (
            status.uptime_ms is not None
            and self._last_uptime is not None
            and status.uptime_ms < self._last_uptime
        )
        if status.uptime_ms is not None:
            self._last_uptime = status.uptime_ms
        if restarted or (previous and now >= self._deadline):
            self.offline(restarted=restarted)
        self._deadline = now + STATUS_TIMEOUT
        self._sleep.update(status, now)
        self._schedule_timer()
        if status.firmware and status.firmware != self.device_info.get("sw_version"):
            self.device_info["sw_version"] = status.firmware
            registry = dr.async_get(self.hass)
            assert self.config_entry is not None
            if device := registry.async_get_device_by_identifier(
                (DOMAIN, self.serial), self.config_entry.entry_id
            ):
                registry.async_update_device(device.id, sw_version=status.firmware)

        if self._pending:
            check, future = self._pending
            if not future.done() and check(status):
                future.set_result(True)

        readings_changed = self._sync_readings()
        if status != self.data or readings_changed:
            self.curves.observe(self.data, status)
            self.async_set_updated_data(status)
        else:
            # Keep the latest clock and uptime without rewriting unchanged states.
            self.data = status
        # Apply a pending daytime target before starting an empty-bed countdown.
        self.curves.observe_occupancy()
        # A returning sleeper can still appear empty during arrival confirmation.
        self.occupancy_power.observe()

    @callback
    def _schedule_timer(self) -> None:
        deadline = min(self._deadline, self._sleep.deadline or self._deadline)
        if self._timer:
            # Most reports push expiry later. Let the earlier timer
            # check again instead of cancelling it twice a second.
            if self._timer.when() <= deadline:
                return
            self._timer.cancel()
        self._timer = self.hass.loop.call_at(deadline, self._expire)

    @callback
    def _expire(self) -> None:
        self._timer = None
        now = self.hass.loop.time()
        if now >= self._deadline:
            self.offline()
            return
        self._sleep.expire(now)
        if self._sync_readings():
            self.occupancy_power.observe()
            self.async_update_listeners()
        self._schedule_timer()

    @callback
    def offline(self, *, restarted: bool = False) -> None:
        """Invalidate both queued and in-flight commands across disconnects."""
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self._generation += 1
        self.curves.interrupt(preserve_bedtimes=not restarted)
        if self._pending and not self._pending[1].done():
            self._pending[1].set_result(False)
        self._sleep = SleepSensors()
        self.readings = self._sleep.readings
        self.occupancy_power.reset()
        if self.data is not None:
            self.async_set_updated_data(None)

    def _live(self) -> Status:
        if self.data is None or self.hass.loop.time() >= self._deadline:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offline"
            )
        return self.data

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[Status]:
        generation = self._generation
        async with self._lock:
            if generation != self._generation:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="offline"
                )
            yield self._live()

    async def _send(self, command: str, check: Confirmation, *, qos: int = 1) -> Status:
        """Install the waiter before publishing. A report may beat the MQTT ack."""
        self._live()
        generation = self._generation
        future = self.hass.loop.create_future()
        self._pending = (check, future)
        try:
            await self.broker.publish(command, qos=qos)
            async with asyncio.timeout(COMMAND_TIMEOUT):
                if not await future or generation != self._generation:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="offline"
                    )
            status = self._live()
            if not check(status):
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="state_changed"
                )
            return status
        except TimeoutError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="unconfirmed"
            ) from err
        finally:
            self._pending = None

    @staticmethod
    def _can_start(
        status: Status, sides: Collection[str], *, scheduled: bool = False
    ) -> None:
        if status.fault or status.safety_ok is False:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="hub_fault"
            )
        if (
            status.system not in ("SYSTEM_OFF", "SYSTEM_ON", "PENDING_ON")
            or any(status.zones[side].enabled is None for side in sides)
            or (
                scheduled
                and (
                    status.fault is not False
                    or status.safety_ok is not True
                    or status.check_water is not False
                )
            )
        ):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="hub_not_ready"
            )
        # A canceled SET can leave a zone enabled while shared power is off.
        # Never let another side's later start inadvertently power that zone.
        if status.system == "SYSTEM_OFF" and any(
            status.zones[side].enabled is not False
            for side in SIDES
            if side not in sides
        ):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="other_side_enabled"
            )

    async def set_targets(self, targets: dict[str, float | None]) -> None:
        """Use the reported target for turn-on. Use one SET BOTH for two targets."""
        if not targets or not targets.keys() <= set(SIDES):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_target"
            )
        # Invalidate any queued curve write before waiting behind other commands.
        for target in targets.values():
            if target is not None:
                try:
                    format_temperature(target)
                except ValueError as err:
                    raise ServiceValidationError(
                        translation_domain=DOMAIN, translation_key="invalid_target"
                    ) from err
        self.occupancy_power.reset()
        for side in targets:
            self.curves.manual(side)
        async with self._transaction() as current:
            self._can_start(current, targets)
            values = {}
            for side in SIDES:
                if side not in targets:
                    continue
                value = (
                    targets[side]
                    if targets[side] is not None
                    else current.zones[side].target
                )
                try:
                    if value is None:
                        raise ValueError
                    values[side] = format_temperature(value)
                except ValueError as err:
                    raise ServiceValidationError(
                        translation_domain=DOMAIN, translation_key="invalid_target"
                    ) from err

            await self._enable_targets(current, values)

    async def _enable_targets(
        self,
        current: Status,
        values: dict[str, str],
        *,
        valid: Callable[[], bool] | None = None,
        undo_if_empty: bool = False,
    ) -> None:
        """Set and confirm all requested zones before starting the shared hub."""

        def matches(status: Status) -> bool:
            return all(
                (zone := status.zones[key]).enabled is True
                and zone.target is not None
                and abs(zone.target - float(text)) <= 0.005001
                for key, text in values.items()
            )

        # A scheduled start must not sit in an MQTT client's QoS 1 retry queue.
        # Both modes still require a new status confirming every command.
        qos = 0 if valid is not None else 1
        zone_name = "BOTH" if len(values) == 2 else next(iter(values)).upper()
        updated = await self._send(
            f"SET {zone_name} {' '.join(values.values())}", matches, qos=qos
        )
        self._can_start(updated, values, scheduled=valid is not None)
        if updated.system == "SYSTEM_OFF":
            # The hub can turn off or the user can cancel while SET is in flight.
            if current.system != "SYSTEM_OFF" or (valid is not None and not valid()):
                if undo_if_empty and self.occupancy_power.can_undo_start():
                    # SET was confirmed but shared power never started. Leaving
                    # both controls enabled would block a later one-side bedtime.
                    await self._send_clear(SIDES, qos=0)
                    return
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="state_changed"
                )
            await self._send(
                "SYSTEM ON",
                lambda s: s.system in ("SYSTEM_ON", "PENDING_ON") and matches(s),
                qos=qos,
            )

    async def set_occupancy_power(
        self, enabled: bool, valid: Callable[[], bool]
    ) -> None:
        """Recheck presence at the front of the queue and before shared startup."""
        async with self._transaction() as current:
            if not valid() or enabled == self.running:
                return
            if not enabled:
                await self._send_clear(SIDES, qos=0)
                return

            cold = current.system == "SYSTEM_OFF"
            if cold and self.curves.reserves_power(commands=2):
                return
            self._can_start(current, SIDES, scheduled=True)
            values = {}
            for side in SIDES:
                target = current.zones[side].target
                if target is None:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="hub_not_ready"
                    )
                values[side] = format_temperature(target)
            await self._enable_targets(
                current,
                values,
                valid=valid,
                undo_if_empty=cold
                and all(current.zones[key].enabled is False for key in SIDES),
            )

    async def start_curve_sides(
        self, targets: dict[str, float], valid: Callable[[], bool]
    ) -> None:
        """A bedtime can enable the selected sides, never an unrelated idle zone."""
        async with self._transaction() as current:
            if not valid():
                return

            self._can_start(current, targets, scheduled=True)
            values = {
                side: format_temperature(targets[side])
                for side in SIDES
                if side in targets
            }
            await self._enable_targets(current, values, valid=valid)

    async def set_curve_target(
        self, side: str, target: float, valid: Confirmation
    ) -> None:
        """After bedtime, adjustments only apply to a still-running side."""
        async with self._transaction() as status:
            if not valid(status):
                return
            value = format_temperature(target)

            def matches(report: Status) -> bool:
                zone = report.zones[side]
                return (
                    report.system == "SYSTEM_ON"
                    and zone.enabled is True
                    and zone.target is not None
                    and abs(zone.target - float(value)) <= 0.005001
                )

            if not matches(status):
                await self._send(f"SET {side.upper()} {value}", matches, qos=0)

    async def clear(self, side: str | None = None) -> None:
        """Clearing one side never sends a command to the opposite side."""
        if side is not None and side not in SIDES:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_target"
            )
        sides = (side,) if side else SIDES
        self.occupancy_power.reset()
        for key in sides:
            self.curves.manual(key, off=True)
        async with self._transaction():
            await self._send_clear(sides, qos=1)

    async def _send_clear(self, sides: tuple[str, ...], *, qos: int) -> None:
        name = "BOTH" if len(sides) == 2 else sides[0].upper()
        await self._send(
            f"CLEAR {name}",
            lambda s: all(s.zones[key].enabled is False for key in sides),
            qos=qos,
        )

    async def set_quiet(self, enabled: bool) -> None:
        async with self._transaction():
            await self._send(
                "FAN QUIET ON" if enabled else "FAN QUIET OFF",
                lambda s: s.quiet is enabled,
            )

    async def set_light(
        self, brightness: int | None, rgb: tuple[int, int, int] | None = None
    ) -> None:
        """Set idle color and dimmer separately, waiting for each change."""
        if (
            rgb is not None
            and (
                len(rgb) != 3
                or any(type(n) is not int or not 0 <= n <= 255 for n in rgb)
            )
        ) or (
            brightness is not None
            and (type(brightness) is not int or not 0 <= brightness <= 100)
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_light"
            )
        async with self._transaction() as current:
            if rgb is not None:
                await self._send(
                    f"IB RGB {rgb[0]} {rgb[1]} {rgb[2]}", lambda s: s.rgb == rgb
                )
            if brightness is None and not current.brightness:
                brightness = 100
            if brightness is not None:
                await self._send(
                    f"IB DIMMER {brightness}", lambda s: s.brightness == brightness
                )
