"""Common device identity and availability."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import OrionCoordinator


class OrionEntity(CoordinatorEntity[OrionCoordinator]):
    """Group each bed's entities by serial across broker changes."""

    _attr_has_entity_name = True

    def __init__(
        self, bed: OrionCoordinator, key: str, *, sleep_side: str | None = None
    ) -> None:
        super().__init__(bed)
        self._attr_device_info = bed.device_info
        self._attr_unique_id = f"{bed.serial}_{key}"
        self._attr_translation_key = key
        self._sleep_side = sleep_side

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and (
            self._sleep_side is None
            or self.coordinator.readings[self._sleep_side] is not None
        )
