"""Entity-targeted actions for each side's locally stored temperature curve."""

from math import isfinite
from typing import Any

import probatio as vol
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.const import Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceNotSupported
from homeassistant.helpers import service

from .const import DOMAIN
from .curve import CURVE_PHASES, MAX_CURVE_POINTS
from .switch import FollowCurve

_CONTROLS = {
    "hold_curve": "hold",
    "resume_curve": "resume",
}


def _revision(value: object) -> int:
    if type(value) is not int or value < 0:
        raise vol.Invalid("Expected a nonnegative revision number")
    return value


def _temperature(value: object) -> int | float:
    # The curve manager validates the range in the selected unit.
    if type(value) is int or (type(value) is float and isfinite(value)):
        return value
    raise vol.Invalid("Expected a temperature in degrees")


_POINT = {
    vol.Required("time"): vol.Match(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z"),
    vol.Required("temperature"): _temperature,
    vol.Optional("name"): str,
}
_SAVE_SCHEMA: dict[str | vol.Marker, Any] = {
    vol.Optional("mode"): vol.In(("steps", "gradual")),
    vol.Required("unit"): vol.In(
        (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
    ),
    vol.Required("points"): vol.All(
        list, vol.Length(min=len(CURVE_PHASES), max=MAX_CURVE_POINTS), [_POINT]
    ),
    vol.Optional("expected_revision"): _revision,
}


_SCHEMAS = {
    "save_curve": _SAVE_SCHEMA,
    "hold_curve": {vol.Optional("until_cancelled", default=False): bool},
}


async def _handle(entity: SwitchEntity, call: ServiceCall) -> None:
    if not isinstance(entity, FollowCurve):
        raise ServiceNotSupported(call.domain, call.service, entity.entity_id)
    curves = entity.coordinator.curves
    if call.service == "save_curve":
        # Resolve the default per target. A single call can edit two sides
        # with different saved modes, including older gradual schedules.
        saved = curves.view(entity.side).attributes["curve"]
        curve = {
            "mode": call.data.get("mode", saved["mode"] if saved else "steps"),
            "unit": call.data["unit"],
            "points": call.data["points"],
        }
        await curves.save(
            entity.side,
            curve,
            expected_revision=call.data.get("expected_revision"),
        )
    else:
        await curves.control(
            entity.side,
            _CONTROLS[call.service],
            until_cancelled=call.data.get("until_cancelled", False),
        )


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Use HA's entity resolution and control permissions for every action."""
    for name in ("save_curve", *_CONTROLS):
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain=Platform.SWITCH,
            entity_device_classes=(SwitchDeviceClass.SWITCH,),
            schema=_SCHEMAS.get(name),
            func=_handle,
        )
