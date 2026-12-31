"""Set up a verified Orion bed without sending discovery commands."""

import re
from ipaddress import ip_address
from typing import Any

import aiomqtt
import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector

from .broker import Broker
from .const import (
    CONF_AUTO_OFF_DELAY,
    CONF_FOLLOW_OCCUPANCY,
    CONF_SERIAL,
    CONF_SWAP_SLEEP_SENSORS,
    DEFAULT_AUTO_OFF_DELAY,
    DEFAULT_PORT,
    DOMAIN,
)
from .protocol import SERIAL


def _valid_host(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return bool(re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*\.?", host))
    return True


class OrionConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """One config entry per physical hub, regardless of MQTT connection."""

    VERSION = 1
    MINOR_VERSION = 3

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}
        self._found: list[str] = []
        self._original: config_entries.ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return OrionOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not self.hass.config_entries.async_has_entries(
            "mqtt", include_disabled=False, include_ignore=False
        ):
            return await self.async_step_broker()
        return self.async_show_menu(step_id="user", menu_options=["shared", "broker"])

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        self._original = self._get_reconfigure_entry()
        return await self.async_step_user()

    async def async_step_shared(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._connection_form("shared", user_input)

    async def async_step_broker(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._connection_form("broker", user_input)

    async def _connection_form(
        self, step: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        fields: dict[Any, Any] = {}
        errors: dict[str, str] = {}
        if step == "broker":
            fields = {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
                vol.Optional(CONF_USERNAME): str,
                vol.Optional(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_SSL, default=False): bool,
            }
        if not self._original:
            fields[vol.Optional(CONF_SERIAL)] = str

        if user_input is not None:
            data = {key: val for key, val in user_input.items() if val != ""}
            if self._original:
                data[CONF_SERIAL] = self._original.data[CONF_SERIAL]
            if serial := data.get(CONF_SERIAL):
                data[CONF_SERIAL] = serial.strip()
                if not SERIAL.fullmatch(data[CONF_SERIAL]):
                    errors[CONF_SERIAL] = "invalid_serial"
            if step == "broker":
                host = data.get(CONF_HOST, "").strip()
                if not _valid_host(host):
                    errors[CONF_HOST] = "invalid_host"
                data[CONF_HOST] = host
                if CONF_PASSWORD in data and not data.get(CONF_USERNAME):
                    errors[CONF_USERNAME] = "username_required"
            if not errors:
                try:
                    self._found = await Broker(self.hass, data).discover()
                except aiomqtt.MqttCodeError as err:
                    code = getattr(err.rc, "value", err.rc)
                    errors["base"] = (
                        "invalid_auth" if code in (4, 5, 134, 135) else "cannot_connect"
                    )
                except (
                    aiomqtt.MqttError,
                    OSError,
                    HomeAssistantError,
                    ValueError,
                    TimeoutError,
                ):
                    errors["base"] = "cannot_connect"
                else:
                    if self._found:
                        self._config = data
                        if data.get(CONF_SERIAL):
                            return await self._finish(data[CONF_SERIAL])
                        return await self.async_step_select()
                    errors["base"] = "no_status"

        suggestions = dict(
            user_input or (self._original.data if self._original else {})
        )
        suggestions.pop(CONF_PASSWORD, None)
        return self.async_show_form(
            step_id=step,
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), suggestions
            ),
        )

    async def async_step_select(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self._finish(user_input[CONF_SERIAL])
        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema(
                {vol.Required(CONF_SERIAL, default=self._found[0]): vol.In(self._found)}
            ),
            last_step=True,
        )

    async def _finish(self, serial: str) -> ConfigFlowResult:
        await self.async_set_unique_id(serial)
        self._config[CONF_SERIAL] = serial
        if self._original:
            self._abort_if_unique_id_mismatch()
            return self.async_update_reload_and_abort(self._original, data=self._config)
        self._abort_if_unique_id_configured()
        # Set the initial switch only for newly added beds. Older entries
        # may have no saved value because automatic power used to start off.
        return self.async_create_entry(
            title=f"Orion Sleep {serial[-6:]}",
            data=self._config,
            options={CONF_FOLLOW_OCCUPANCY: True},
        )


class OrionOptionsFlow(config_entries.OptionsFlow):
    """Configure sleep sensors and automatic power independently for each bed."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        # Curves and the Follow occupancy switch can change while this is open.
        options = self.config_entry.options
        errors = {}
        if user_input is not None:
            delay = user_input[CONF_AUTO_OFF_DELAY]
            if delay.is_integer():
                return self.async_create_entry(
                    title="",
                    data={**options, **user_input, CONF_AUTO_OFF_DELAY: int(delay)},
                )
            errors[CONF_AUTO_OFF_DELAY] = "whole_seconds"
            options = user_input

        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SWAP_SLEEP_SENSORS,
                        default=options.get(CONF_SWAP_SLEEP_SENSORS, False),
                    ): bool,
                    vol.Required(
                        CONF_AUTO_OFF_DELAY,
                        default=options.get(
                            CONF_AUTO_OFF_DELAY, DEFAULT_AUTO_OFF_DELAY
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1,
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                            unit_of_measurement="s",
                        )
                    ),
                }
            ),
        )
