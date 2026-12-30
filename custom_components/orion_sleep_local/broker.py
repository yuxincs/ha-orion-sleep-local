"""Transport for a dedicated broker or Home Assistant's existing MQTT client."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from typing import Any

import aiomqtt
from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.util.ssl import client_context

from .const import CONF_SERIAL, DEFAULT_PORT, DISCOVERY_TOPIC, DOMAIN, PUBLISH_TIMEOUT
from .protocol import Status, parse_status

_LOGGER = logging.getLogger(__name__)
DISCOVERY_SECONDS = 4
CONNECT_TIMEOUT = 8
type Receiver = Callable[[Status], None]


class Broker:
    """Subscribe to one serial at runtime. Wildcards are only for initial setup."""

    def __init__(self, hass: HomeAssistant, config: Mapping[str, Any]) -> None:
        self.hass = hass
        self.config = config
        self.serial = config.get(CONF_SERIAL)
        self.topic = f"orion/{self.serial}/out" if self.serial else DISCOVERY_TOPIC
        self._client: aiomqtt.Client | None = None

    def _receive(
        self, message: aiomqtt.Message | mqtt.ReceiveMessage, receive: Receiver
    ) -> None:
        if message.retain:
            return
        status = parse_status(str(message.topic), message.payload)
        if status is not None and (not self.serial or status.serial == self.serial):
            receive(status)

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiomqtt.Client]:
        """Open a new clean MQTT session with no queued commands to replay."""
        async with aiomqtt.Client(
            self.config[CONF_HOST],
            self.config.get(CONF_PORT, DEFAULT_PORT),
            username=self.config.get(CONF_USERNAME),
            password=self.config.get(CONF_PASSWORD),
            tls_context=client_context() if self.config.get(CONF_SSL) else None,
            timeout=CONNECT_TIMEOUT,
            max_queued_incoming_messages=64,
        ) as client:
            codes = await client.subscribe(self.topic, qos=1)
            if not codes or any(
                code >= 128 if isinstance(code, int) else code.is_failure
                for code in codes
            ):
                raise aiomqtt.MqttError("Subscription refused")
            yield client

    async def _subscribe(self, receive: Receiver) -> Callable[[], None]:
        """Use raw bytes because a firmware version string can be invalid UTF-8."""
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN, translation_key="mqtt_unavailable"
            )

        @callback
        def on_message(message: mqtt.ReceiveMessage) -> None:
            self._receive(message, receive)

        return await mqtt.async_subscribe(
            self.hass, self.topic, on_message, qos=1, encoding=None
        )

    async def discover(self) -> list[str]:
        """Passively identify beds. A working TCP session alone proves very little."""
        found: set[str] = set()
        selected = asyncio.Event()

        def add(status: Status) -> None:
            found.add(status.serial)
            if self.serial:
                selected.set()

        if CONF_HOST in self.config:
            async with self._connect() as client:
                with suppress(TimeoutError):
                    async with asyncio.timeout(DISCOVERY_SECONDS):
                        async for message in client.messages:
                            self._receive(message, add)
                            if selected.is_set():
                                break
        else:
            unsubscribe = await self._subscribe(add)
            try:
                if not mqtt.is_connected(self.hass):
                    raise HomeAssistantError("MQTT disconnected")
                with suppress(TimeoutError):
                    async with asyncio.timeout(DISCOVERY_SECONDS):
                        await selected.wait()
            finally:
                unsubscribe()
        return sorted(found)

    async def start(
        self, entry: ConfigEntry, receive: Receiver, offline: Callable[[], None]
    ) -> None:
        """Tie subscriptions, disconnects and reconnections to the config entry."""
        if CONF_HOST in self.config:
            entry.async_create_background_task(
                self.hass, self._listen(receive, offline), "Orion Sleep MQTT"
            )
            return

        @callback
        def on_connection(connected: bool) -> None:
            if not connected:
                offline()

        entry.async_on_unload(await self._subscribe(receive))
        entry.async_on_unload(
            mqtt.async_subscribe_connection_status(self.hass, on_connection)
        )

    async def _listen(self, receive: Receiver, offline: Callable[[], None]) -> None:
        delay = 1
        while True:
            try:
                async with self._connect() as client:
                    self._client = client
                    async for message in client.messages:
                        self._receive(message, receive)
                        delay = 1
            except (aiomqtt.MqttError, OSError, TimeoutError) as err:
                if delay == 1:
                    _LOGGER.warning(
                        "Lost Orion MQTT connection (%s), retrying", type(err).__name__
                    )
            finally:
                self._client = None
                offline()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def publish(self, command: str, *, qos: int = 1) -> None:
        """Only the controller constructs commands. Never retain them."""
        topic = f"orion/{self.serial}/in"
        try:
            async with asyncio.timeout(PUBLISH_TIMEOUT):
                if CONF_HOST not in self.config:
                    if not mqtt.is_connected(self.hass):
                        raise HomeAssistantError(
                            translation_domain=DOMAIN, translation_key="offline"
                        )
                    await mqtt.async_publish(
                        self.hass, topic, command, qos=qos, retain=False
                    )
                elif self._client is not None:
                    await self._client.publish(topic, command, qos=qos, retain=False)
                else:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="offline"
                    )
        except (aiomqtt.MqttError, OSError, TimeoutError, KeyError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="publish_failed"
            ) from err
