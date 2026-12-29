"""Stop temperature control on both sides with a single command."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OrionConfigEntry
from .entity import OrionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ClearBoth(entry.runtime_data, "turn_off_both")])


class ClearBoth(OrionEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.coordinator.clear()
