"""Per-side occupancy and hub-reported problems."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIDES
from .coordinator import OrionConfigEntry
from .entity import OrionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    bed = entry.runtime_data
    async_add_entities(
        [Occupancy(bed, f"{side}_occupancy", sleep_side=side) for side in SIDES]
        + [Problem(bed, key) for key in ("fault", "safety_problem", "check_water")]
    )


class Occupancy(OrionEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    @property
    def extra_state_attributes(self) -> dict[str, bool] | None:
        """Explain an ambiguous reading without exposing rates or other sides."""
        assert self._sleep_side is not None
        reading = self.coordinator.readings[self._sleep_side]
        return {"possible_echo": True} if reading and reading.possible_echo else None

    @property
    def is_on(self) -> bool | None:
        assert self._sleep_side is not None
        reading = self.coordinator.readings[self._sleep_side]
        return reading.occupied if reading else None


class Problem(OrionEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        if not (status := self.coordinator.data):
            return None
        if self.translation_key == "safety_problem":
            return None if status.safety_ok is None else not status.safety_ok
        if self.translation_key == "check_water":
            return status.check_water
        return status.fault
