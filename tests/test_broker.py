"""Dedicated MQTT failures and recovery, without a network connection."""

import asyncio
import json
from unittest.mock import patch

import aiomqtt
import pytest
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.orion_sleep_local.broker import Broker
from custom_components.orion_sleep_local.const import DOMAIN


async def test_reconnect_waits_for_fresh_status(hass):
    """A new connection must subscribe again and ignore the old retained value."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Simulator",
        unique_id="TEST",
        data={"host": "broker.test", "serial": "TEST"},
    )
    entry.add_to_hass(hass)
    disconnected = asyncio.Event()
    reconnected = asyncio.Event()
    resume = asyncio.Event()
    sessions = 0
    topic = "orion/TEST/out"

    def report(value, retained):
        status = {"type": "status", "serial": "TEST", "temps": {"ib_left": value}}
        return aiomqtt.Message(topic, json.dumps(status).encode(), 1, retained, 1, None)

    async def messages():
        nonlocal sessions
        sessions += 1
        if sessions == 1:
            yield report(20, False)
            disconnected.set()
            raise aiomqtt.MqttError("Connection dropped")
        yield report(30, True)
        reconnected.set()
        await resume.wait()
        yield report(22, False)
        await asyncio.Event().wait()

    with patch.object(aiomqtt, "Client") as factory:
        client = factory.return_value.__aenter__.return_value
        client.subscribe.return_value = [1]
        client.messages.__aiter__.side_effect = messages
        assert await hass.config_entries.async_setup(entry.entry_id)
        try:
            bed = entry.runtime_data
            async with asyncio.timeout(5):
                await disconnected.wait()
                assert bed.data is None
                await reconnected.wait()
                assert bed.data is None
                resume.set()
                await asyncio.sleep(0)
                assert bed.data.zones["left"].temperature == 22
            assert client.subscribe.await_count == 2
            client.subscribe.assert_awaited_with(topic, qos=1)
            client.publish.assert_not_awaited()
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_missing_client_or_denied_subscription(hass):
    with pytest.raises(ConfigEntryNotReady):
        await Broker(hass, {}).discover()
    broker = Broker(hass, {"host": "broker.test", "serial": "TEST"})
    with patch.object(aiomqtt, "Client") as factory:
        client = factory.return_value.__aenter__.return_value
        client.subscribe.return_value = [128]
        with pytest.raises(aiomqtt.MqttError, match="Subscription refused"):
            await broker.discover()
        client.publish.assert_not_awaited()
    with pytest.raises(HomeAssistantError) as error:
        await broker.publish("CLEAR LEFT")
    assert error.value.translation_key == "offline"
