"""Round-trip a Home Assistant climate action through a private loopback broker."""

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

import aiomqtt
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from paho.mqtt.subscribeoptions import SubscribeOptions
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.orion_sleep_local.const import DOMAIN

HOST = "127.0.0.1"


@pytest.fixture
async def broker_port(
    socket_enabled: None, unused_tcp_port: int, tmp_path: Path
) -> AsyncIterator[int]:
    """Only connect after our own Mosquitto process has bound the loopback port."""
    executable = shutil.which("mosquitto") or shutil.which(
        "/opt/homebrew/sbin/mosquitto"
    )
    if executable is None:
        pytest.skip("Install Mosquitto to exercise the loopback MQTT test")

    config = tmp_path / "mosquitto.conf"
    await asyncio.to_thread(
        config.write_text,
        f"listener {unused_tcp_port} {HOST}\nallow_anonymous true\npersistence false\n",
    )
    broker = await asyncio.create_subprocess_exec(
        executable, "-c", str(config), cwd=tmp_path, stderr=asyncio.subprocess.PIPE
    )
    try:
        assert broker.stderr is not None
        async with asyncio.timeout(5):
            await broker.stderr.readuntil(b" running\n")
        yield unused_tcp_port
    finally:
        if broker.returncode is None:
            broker.terminate()
        await broker.wait()


def _status(left_target: float) -> str:
    return json.dumps(
        {
            "type": "status",
            "serial": "SIM123",
            "system_state": "SYSTEM_ON",
            "tec": {
                "left": {"control_enabled": True, "setpoint": left_target},
                "right": {"control_enabled": True, "setpoint": 24},
            },
            "temps": {"ib_left": 23, "ib_right": 24},
            "safetyOk": True,
            "errors": {"PUMP_CURRENT": 0},
        }
    )


async def test_climate_round_trip(hass: HomeAssistant, broker_port: int) -> None:
    """Verify the wire command, then confirm the change with fresh telemetry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": HOST, "port": broker_port, "serial": "SIM123"},
        unique_id="SIM123",
        title="Orion Sleep SIM123",
    )
    entry.add_to_hass(hass)
    async with aiomqtt.Client(
        HOST, broker_port, protocol=aiomqtt.ProtocolVersion.V5
    ) as hub:
        # MQTT normally clears the retain bit for live subscribers.
        await hub.subscribe(
            "orion/SIM123/in", options=SubscribeOptions(qos=1, retainAsPublished=True)
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        try:
            left = er.async_get(hass).async_get_entity_id(
                "climate", DOMAIN, "SIM123_left"
            )
            assert left is not None
            async with asyncio.timeout(5):
                # Repeat until the integration's background subscription is ready.
                while (state := hass.states.get(left)) is None or state.attributes.get(
                    "temperature"
                ) != 22:
                    await hub.publish("orion/SIM123/out", _status(22), qos=1)
                    await asyncio.sleep(0.05)
                assert state.attributes["current_temperature"] == 23

                async with asyncio.TaskGroup() as group:
                    group.create_task(
                        hass.services.async_call(
                            "climate",
                            "set_temperature",
                            {"entity_id": left, "temperature": 21.5},
                            blocking=True,
                        )
                    )
                    command = await anext(hub.messages)
                    assert command.payload == b"SET LEFT 21.5"
                    assert command.qos == 1
                    assert not command.retain
                    await hub.publish("orion/SIM123/out", _status(21.5), qos=1)
            await hass.async_block_till_done()
            assert hass.states.get(left).attributes["temperature"] == 21.5
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.state is ConfigEntryState.NOT_LOADED
