"""Pad temperatures, sleep readings, local curves and hub sensors."""

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIDES
from .coordinator import OrionConfigEntry, OrionCoordinator
from .curve import CURVE_PHASES
from .entity import OrionEntity

PARALLEL_UPDATES = 0

HUB = (
    SensorEntityDescription(key="system", entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)
PAD = (
    SensorEntityDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(key="heart", native_unit_of_measurement="bpm"),
    SensorEntityDescription(key="breathing", native_unit_of_measurement="breaths/min"),
)
CURVE = (
    SensorEntityDescription(
        key="curve_phase",
        device_class=SensorDeviceClass.ENUM,
        options=["none", *CURVE_PHASES, "custom", "hold"],
    ),
    SensorEntityDescription(key="curve_next", device_class=SensorDeviceClass.TIMESTAMP),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    bed = entry.runtime_data
    async_add_entities(
        [OrionSensor(bed, description) for description in HUB]
        + [OrionSensor(bed, description, side) for side in SIDES for description in PAD]
        + [
            CurveSensor(bed, description, side)
            for side in SIDES
            for description in CURVE
        ]
    )


class OrionSensor(OrionEntity, SensorEntity):
    def __init__(
        self,
        bed: OrionCoordinator,
        description: SensorEntityDescription,
        side: str | None = None,
    ) -> None:
        key = f"{side}_{description.key}" if side else description.key
        super().__init__(
            bed,
            key,
            sleep_side=side if description.key in ("heart", "breathing") else None,
        )
        self.entity_description = description
        self.side = side

    @property
    def native_value(self) -> float | str | None:
        if not (status := self.coordinator.data):
            return None
        key = self.entity_description.key
        if not self.side:
            return getattr(status, key)
        if key == "temperature":
            return status.zones[self.side].temperature
        return getattr(self.coordinator.readings[self.side], key, None)


class CurveSensor(OrionEntity, SensorEntity):
    """Expose the saved schedule and its next change independently of MQTT."""

    def __init__(
        self, bed: OrionCoordinator, description: SensorEntityDescription, side: str
    ) -> None:
        super().__init__(bed, f"{side}_{description.key}")
        self.entity_description = description
        self.side = side

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str | datetime | None:
        view = self.coordinator.curves.view(self.side)
        return (
            view.phase if self.entity_description.key == "curve_phase" else view.next_at
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "curve_phase":
            return self.coordinator.curves.view(self.side).attributes
        return None
