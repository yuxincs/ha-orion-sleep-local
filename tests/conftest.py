"""Load this repository as a Home Assistant custom integration."""

from unittest.mock import Mock

import pytest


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
