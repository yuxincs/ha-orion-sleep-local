"""Exercise passive bed discovery through Home Assistant's config flow."""

import json
from unittest.mock import patch

import aiomqtt
import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)

from custom_components.orion_sleep_local.const import CONF_FOLLOW_OCCUPANCY, DOMAIN

BROKER = {"host": "broker.test", "port": 8883, "ssl": True}
LOGIN = {"username": "demo", "password": "test-only"}


def frame(
    serial: str, *, retain: bool = False, topic_id: str | None = None
) -> aiomqtt.Message:
    payload = {"type": "status", "serial": serial, "temps": {"ib_left": 21}}
    return aiomqtt.Message(
        f"orion/{topic_id or serial}/out",
        json.dumps(payload).encode(),
        1,
        retain,
        1,
        None,
    )


@pytest.fixture(autouse=True)
def no_runtime():
    """Isolate setup from the long-lived runtime subscription."""
    with patch(
        "custom_components.orion_sleep_local.async_setup_entry", return_value=True
    ):
        yield


@pytest.fixture
def broker():
    """Replace only the dedicated MQTT client, leaving discovery intact."""
    with patch.object(aiomqtt, "Client") as factory:
        client = factory.return_value.__aenter__.return_value
        client.subscribe.return_value = [1]
        client.messages.__aiter__.return_value = []
        yield factory, client


async def configure_broker(
    hass: HomeAssistant, **fields
) -> config_entries.ConfigFlowResult:
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "broker"
    return await flow.async_configure(result["flow_id"], BROKER | fields)


def assert_password_hidden(result: config_entries.ConfigFlowResult) -> None:
    fields = result["data_schema"].schema
    assert fields["password"].config["type"] == "password"
    password = next(k for k in fields if k == "password")
    assert "suggested_value" not in (password.description or {})


async def test_select_live_bed(hass: HomeAssistant, broker) -> None:
    factory, client = broker
    client.messages.__aiter__.return_value = [
        frame("BED_B"),
        frame("STALE", retain=True),
        frame("WRONG", topic_id="OTHER"),
        frame("BED_A"),
        frame("BED_A"),
    ]
    result = await configure_broker(hass, serial="", **LOGIN)
    assert result["step_id"] == "select"
    assert result["data_schema"].schema["serial"].container == ["BED_A", "BED_B"]
    context = factory.call_args.kwargs["tls_context"]
    assert context is not None and context.check_hostname
    assert all(factory.call_args.kwargs[key] == value for key, value in LOGIN.items())
    client.subscribe.assert_awaited_once_with("orion/+/out", qos=1)
    client.publish.assert_not_called()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"serial": "BED_B"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "BED_B"
    assert result["result"].options[CONF_FOLLOW_OCCUPANCY] is True
    assert result["data"] == BROKER | LOGIN | {"serial": "BED_B"}


async def test_shared_mqtt(hass: HomeAssistant, mqtt_mock) -> None:
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "shared"})
    assert result["step_id"] == "shared"
    report = frame("BED_A")
    hass.loop.call_soon(
        async_fire_mqtt_message, hass, str(report.topic), report.payload
    )
    result = await flow.async_configure(result["flow_id"], {"serial": " BED_A "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"serial": "BED_A"}
    assert result["result"].options[CONF_FOLLOW_OCCUPANCY] is True
    mqtt_mock.async_publish.assert_not_called()


async def test_duplicate_across_brokers(hass: HomeAssistant, broker) -> None:
    serial = {"serial": "BED_A"}
    MockConfigEntry(domain=DOMAIN, data=serial, unique_id="BED_A").add_to_hass(hass)
    _, client = broker
    client.messages.__aiter__.return_value = [frame("BED_A")]
    result = await configure_broker(hass, **serial)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        ({"host": "mqtt://broker.test:1883"}, {"host": "invalid_host"}),
        ({"serial": "bed/+"}, {"serial": "invalid_serial"}),
        ({"password": "test-only"}, {"username": "username_required"}),
    ],
)
async def test_invalid_input(hass: HomeAssistant, broker, fields, errors) -> None:
    factory, _ = broker
    result = await configure_broker(hass, **fields)
    assert result["errors"] == errors
    assert_password_hidden(result)
    factory.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (aiomqtt.MqttCodeError(5), "invalid_auth"),
        (aiomqtt.MqttError(), "cannot_connect"),
        (None, "no_status"),
    ],
)
async def test_broker_errors(hass: HomeAssistant, broker, failure, reason) -> None:
    factory, client = broker
    factory.return_value.__aenter__.side_effect = failure
    client.messages.__aiter__.return_value = [
        frame("BED_A", retain=True),
        frame("BED_B"),
    ]
    result = await configure_broker(hass, serial="BED_A", **LOGIN)
    assert result["errors"] == {"base": reason}
    assert_password_hidden(result)
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize(
    "options", [{}, {CONF_FOLLOW_OCCUPANCY: False}, {CONF_FOLLOW_OCCUPANCY: True}]
)
async def test_reconfigure_keeps_serial_and_occupancy_setting(
    hass: HomeAssistant, broker, options
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="BED_A",
        data=BROKER | LOGIN | {"serial": "BED_A"},
        options=options,
    )
    entry.add_to_hass(hass)
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert "serial" not in result["data_schema"].schema
    assert_password_hidden(result)
    _, client = broker
    client.messages.__aiter__.return_value = [frame("BED_B"), frame("BED_A")]
    result = await flow.async_configure(result["flow_id"], {"host": "new.test"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.options == options
    client.subscribe.assert_awaited_once_with("orion/BED_A/out", qos=1)
    assert entry.data == {
        "host": "new.test",
        "serial": "BED_A",
        "port": 1884,
        "ssl": False,
    }
