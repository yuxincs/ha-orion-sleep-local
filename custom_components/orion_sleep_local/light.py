"""Hub light with the requested idle color and independent brightness."""

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OrionConfigEntry, OrionCoordinator
from .entity import OrionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([HubLight(entry.runtime_data)])


class HubLight(OrionEntity, LightEntity):
    _attr_color_mode = ColorMode.RGB

    def __init__(self, bed: OrionCoordinator) -> None:
        super().__init__(bed, "hub_light")
        self._attr_supported_color_modes = {ColorMode.RGB}

    @property
    def is_on(self) -> bool | None:
        return bool(value) if (value := self.brightness) is not None else None

    @property
    def brightness(self) -> int | None:
        if (status := self.coordinator.data) and status.brightness is not None:
            return round(status.brightness * 255 / 100)
        return None

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return status.rgb if (status := self.coordinator.data) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        percent = None
        if (value := kwargs.get(ATTR_BRIGHTNESS)) is not None:
            percent = max(1, round(value * 100 / 255)) if value else 0
        rgb = tuple(kwargs[ATTR_RGB_COLOR]) if ATTR_RGB_COLOR in kwargs else None
        await self.coordinator.set_light(percent, rgb)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.set_light(0)
