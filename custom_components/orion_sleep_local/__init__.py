"""Orion Sleep Local."""

import probatio as vol
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import ATTR_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_loaded_integration
from homeassistant.setup import async_when_setup

from . import curve_services
from .const import CONF_SERIAL, DOMAIN, MAX_TEMP_C, MIN_TEMP_C
from .coordinator import OrionConfigEntry, OrionCoordinator
from .protocol import SERIAL

PLATFORMS = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_CARD = "orion-sleep-card.js"
_TEMPERATURE = vol.All(vol.Coerce(float), vol.Range(min=MIN_TEMP_C, max=MAX_TEMP_C))


async def _async_register_card(hass: HomeAssistant, _component: str) -> None:
    """Expose only the bundled card, with a fresh URL on each release."""
    integration = async_get_loaded_integration(hass, DOMAIN)
    path = integration.file_path / "frontend" / _CARD
    url = f"/{DOMAIN}/{_CARD}"
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(path))])
    frontend.add_extra_js_url(hass, f"{url}?v={integration.version}")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and optional dashboard card once for all beds."""
    async_when_setup(hass, frontend.DOMAIN, _async_register_card)
    curve_services.async_setup(hass)

    async def set_temperatures(call: ServiceCall) -> None:
        _, entry = service.async_get_device_and_config_entry(
            hass, DOMAIN, call.data[ATTR_DEVICE_ID]
        )
        left = call.data["left"]
        await entry.runtime_data.set_targets(
            {"left": left, "right": call.data.get("right", left)}
        )

    hass.services.async_register(
        DOMAIN,
        "set_temperatures",
        set_temperatures,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Required("left"): _TEMPERATURE,
                vol.Optional("right"): _TEMPERATURE,
            }
        ),
    )
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: OrionConfigEntry) -> bool:
    """Mark support for the optional schedule recovery fields in entry options."""
    if entry.version != 1:
        return False
    if entry.minor_version == 1:
        # CurveManager validates each saved profile before filling in the new
        # fields. A missing pause flag must never authorize an automatic start.
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OrionConfigEntry) -> bool:
    """Create entities immediately, and wait for telemetry before enabling them."""
    serial = entry.data.get(CONF_SERIAL)
    if (
        not isinstance(serial, str)
        or not SERIAL.fullmatch(serial)
        or serial != entry.unique_id
    ):
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_entry"
        )
    bed = entry.runtime_data = OrionCoordinator(hass, entry)
    await bed.broker.start(entry, bed.receive, bed.offline)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OrionConfigEntry) -> bool:
    """Unload entity platforms before releasing the subscription."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
