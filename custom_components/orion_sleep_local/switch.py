"""Orion quiet fan mode and local temperature curves."""

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIDES
from .coordinator import OrionConfigEntry, OrionCoordinator
from .entity import OrionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    bed = entry.runtime_data
    async_add_entities(
        [QuietMode(bed, "quiet_mode"), *(FollowCurve(bed, side) for side in SIDES)]
    )


class FollowCurve(OrionEntity, SwitchEntity):
    """Enable or disable one side's saved curve without switching the pad on."""

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, bed: OrionCoordinator, side: str) -> None:
        super().__init__(bed, f"{side}_follow_curve")
        self.side = side

    @property
    def available(self) -> bool:
        """The curve is stored locally, even when the hub is offline."""
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.curves.view(self.side).enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.curves.control(self.side, "start")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.curves.control(self.side, "stop")


class QuietMode(OrionEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        return status.quiet if (status := self.coordinator.data) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.set_quiet(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.set_quiet(False)
