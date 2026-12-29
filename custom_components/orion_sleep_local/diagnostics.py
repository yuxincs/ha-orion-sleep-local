"""Allowlisted diagnostics. Omit identifiers, network details and sleep readings."""

from typing import Any

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .coordinator import OrionConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OrionConfigEntry
) -> dict[str, Any]:
    status = entry.runtime_data.data
    return {
        "connection": "dedicated" if CONF_HOST in entry.data else "shared",
        "online": status is not None,
        "firmware": status.firmware if status else None,
        "system": status.system if status else None,
        "fault": status.fault if status else None,
        "safety_ok": status.safety_ok if status else None,
        "check_water": status.check_water if status else None,
    }
