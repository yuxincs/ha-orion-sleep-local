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
from .curve import CURVE_PHASES
from .switch import FollowCurve

_CONTROLS = {
    "hold_curve": "hold",
    "resume_curve": "resume",
    "skip_tonight": "skip",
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
}
_SAVE_SCHEMA: dict[str | vol.Marker, Any] = {
    vol.Required("mode"): vol.In(("steps", "gradual")),
    vol.Required("unit"): vol.In(
        (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
    ),
    vol.Required("points"): vol.All(
        list, vol.Length(min=len(CURVE_PHASES), max=len(CURVE_PHASES)), [_POINT]
    ),
    vol.Optional("expected_revision"): _revision,
}


async def _handle(entity: SwitchEntity, call: ServiceCall) -> None:
    if not isinstance(entity, FollowCurve):
        raise ServiceNotSupported(call.domain, call.service, entity.entity_id)
    curves = entity.coordinator.curves
    if call.service == "save_curve":
        curve = {key: call.data[key] for key in ("mode", "unit", "points")}
        await curves.save(
            entity.side,
            curve,
            expected_revision=call.data.get("expected_revision"),
        )
    else:
        await curves.control(entity.side, _CONTROLS[call.service])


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
            schema=_SAVE_SCHEMA if name == "save_curve" else None,
            func=_handle,
        )
