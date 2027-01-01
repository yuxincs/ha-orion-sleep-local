"""Load this repository as a Home Assistant custom integration."""

from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.syrupy import HomeAssistantSnapshotExtension
from syrupy.assertion import SnapshotAssertion


@pytest.fixture
def snapshot(snapshot: SnapshotAssertion) -> SnapshotAssertion:
    """Use Home Assistant's serializers for states, registry entries and flows."""
    return snapshot.use_extension(HomeAssistantSnapshotExtension)


@pytest.fixture
def replay_clock(hass, freezer, monkeypatch):
    """Allow simulated one-second clock jumps without asyncio slow-task warnings."""
    monkeypatch.setattr(hass.loop, "slow_callback_duration", 2.0)
    return freezer


@pytest.fixture(autouse=True)
def _custom_components(enable_custom_integrations):
    """Allow loading custom components from the project root."""


@pytest.fixture
async def mqtt_mock(mqtt_mock, mqtt_client_mock):
    """Pair the upstream MQTT fixture's fake socket open with a close."""
    try:
        yield mqtt_mock
    finally:
        mqtt_client_mock.on_socket_close(
            mqtt_client_mock, None, Mock(fileno=Mock(return_value=-1))
        )
