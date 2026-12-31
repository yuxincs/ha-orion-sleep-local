"""Single-target heating and cooling for each pad."""

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, MAX_TEMP_C, MIN_TEMP_C, SIDES
from .coordinator import OrionConfigEntry, OrionCoordinator
from .entity import OrionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(OrionClimate(entry.runtime_data, side) for side in SIDES)


class OrionClimate(OrionEntity, ClimateEntity):
    """The hub chooses heating or cooling to reach one target."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_TEMP_C
    _attr_max_temp = MAX_TEMP_C
    _attr_target_temperature_step = 1
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, bed: OrionCoordinator, side: str) -> None:
        super().__init__(bed, side)
        self._attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT_COOL]
        self.side = side

    @property
    def current_temperature(self) -> float | None:
        if status := self.coordinator.data:
            return status.zones[self.side].temperature
        return None

    @property
    def target_temperature(self) -> float | None:
        if status := self.coordinator.data:
            return self.coordinator.temperatures.target(status, self.side)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, bool | float | str | None] | None:
        """A zone can still be enabled while shared power makes it appear off."""
        if status := self.coordinator.data:
            return {
                "control_enabled": status.zones[self.side].enabled,
                **self.coordinator.temperatures.attributes(status, self.side),
            }
        return None

    @property
    def hvac_mode(self) -> HVACMode | None:
        if not (status := self.coordinator.data):
            return None
        enabled = status.zones[self.side].enabled
        if status.is_off(self.side):
            return HVACMode.OFF
        if enabled is True and status.system in ("PENDING_ON", "SYSTEM_ON"):
            return HVACMode.HEAT_COOL
        return None

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.clear(self.side)
        elif hvac_mode == HVACMode.HEAT_COOL:
            await self.coordinator.set_target(self.side)
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_mode"
            )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if kwargs.get(ATTR_HVAC_MODE, HVACMode.HEAT_COOL) != HVACMode.HEAT_COOL:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_mode"
            )
        target = kwargs[ATTR_TEMPERATURE]
        if ATTR_HVAC_MODE not in kwargs:
            await self.coordinator.adjust_temperature(self.side, target)
        else:
            await self.coordinator.set_target(self.side, target)
