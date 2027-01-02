"""Next-start temperatures with Home Assistant and a simulated MQTT bed."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import STORAGE_KEY
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import flush_store
from test_command_queue import pending, rejected
from test_curve_bedtime import arm
from test_curve_bedtime import idle as idle
from test_curve_runtime import BEDTIME, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub
from test_occupancy_power import arrive, depart, enable
from test_occupancy_power import report as report

pytestmark = pytest.mark.freeze_time(BEDTIME)


async def test_saved_temperature_and_manual_shutoff_survive_shutdown(
    hass, hass_storage, hub, curves, advance
):
    await start(curves)
    await hub.call("climate", "left", "turn_off")
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await advance(60)
    assert curves.view("left").attributes["status"] == "skipped"
    assert hub.commands == ["CLEAR LEFT"]

    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await flush_store(hass.config_entries._store)
    entries = hass_storage[STORAGE_KEY]["data"]["entries"]
    options = next(e["options"] for e in entries if e["entry_id"] == hub.entry.entry_id)
    assert options["next_start_temperatures_c"] == {"left": 25}
    assert "skip_until" in options["temperature_curves"]["left"]


async def test_queued_adjustment_cannot_restart_a_stopped_side(hass, hub, report):
    await report()
    bed = hub.entry.runtime_data
    async with bed.commands.lock:
        queued = asyncio.create_task(bed.adjust_temperature("left", 24))
        await asyncio.sleep(0)
        assert not queued.done()
        hub.raw["tec"]["left"]["control_enabled"] = False
        hub.push()
        await hass.async_block_till_done()
    await rejected(queued, "state_changed")
    assert not hub.commands
    assert hub.state("climate", "left").attributes["temperature"] == 22


async def test_late_fresh_report_can_confirm_an_unchanged_target(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    hub.auto_respond = False
    with (
        patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0),
        pytest.raises(HomeAssistantError),
    ):
        await hub.call("climate", "left", "set_temperature", temperature=22)
    assert hub.state("climate", "left").attributes["target_status"] == "failed"
    hub.push(retain=True)
    await hass.async_block_till_done()
    assert hub.state("climate", "left").attributes["target_status"] == "failed"
    hub.push()
    await hass.async_block_till_done()
    assert hub.state("climate", "left").attributes["target_status"] == "reported"
    assert hub.commands == ["SET LEFT 22"]


async def test_off_target_survives_reload_and_is_consumed_once(hass, hub, report):
    hass.config.units = US_CUSTOMARY_SYSTEM
    await report()
    await hub.call("climate", "right", "set_temperature", temperature=69)
    right = hub.state("climate", "right")
    assert right.state == "off"
    assert right.attributes["temperature"] == 69
    assert right.attributes["target_status"] == "saved"
    assert hub.raw["tec"]["right"] == {"setpoint": 24, "control_enabled": False}
    assert hub.state("climate", "left").state == "heat_cool"
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    assert hub.state("climate", "right").state == "unavailable"
    hub.raw["tec"]["right"]["setpoint"] = 21
    await report()
    assert hub.state("climate", "right").attributes["temperature"] == 69
    assert not hub.commands

    await hub.call("climate", "right", "turn_on")
    assert hub.commands == ["SET RIGHT 20.56"]
    assert hub.state("climate", "right").attributes["target_status"] == "reported"
    hub.raw["tec"]["right"]["setpoint"] = 25
    await report()
    await hub.call("climate", "right", "turn_off")
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report()
    assert hub.state("climate", "right").attributes["temperature"] == 77
    assert hub.commands == ["SET RIGHT 20.56", "CLEAR RIGHT"]


async def test_off_edit_preserves_neighbor_departure_and_waits_for_its_own_arrival(
    hub, report
):
    await enable(hub, delay=5)
    await depart(report)
    await hub.call("climate", "right", "set_temperature", temperature=27)
    await report(after=5)
    assert hub.commands == ["CLEAR LEFT"]
    hub.raw["system_state"] = "SYSTEM_OFF"
    hub.raw["tec"]["left"]["setpoint"] = 20.5
    await arrive(report)
    assert hub.commands[1:] == ["SET LEFT 20.5", "SYSTEM ON"]
    assert hub.state("climate", "right").state == "off"
    assert hub.state("climate", "right").attributes["target_status"] == "saved"
    await report(0, 0)
    await report(0, 0, after=3)
    assert hub.commands[3:] == ["SET RIGHT 27"]
    assert hub.state("climate", "right").attributes["temperature"] == 27
    assert hub.state("climate", "right").attributes["target_status"] == "reported"


async def test_failed_occupancy_start_is_visible_without_a_dashboard_request(
    hub, idle, report
):
    await enable(hub)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    hub.auto_respond = False
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0):
        await arrive(report)
    assert hub.commands == ["SET LEFT 25"]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["target_status"] == "failed"
    assert hub.state("climate", "right").state == "off"
    assert hub.state("climate", "right").attributes["target_status"] == "reported"
    assert hub.state("climate", "left").attributes["temperature"] == 25
    await hub.call("climate", "left", "set_temperature", temperature=26)
    assert hub.state("climate", "left").attributes["target_status"] == "saved"
    assert hub.commands == ["SET LEFT 25"]


async def test_bedtime_overrides_only_the_starting_side(hub, idle, advance):
    await arm(idle)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await hub.call("climate", "right", "set_temperature", temperature=27)
    await advance(60)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]
    assert hub.state("climate", "left").attributes["temperature"] == 19
    await hub.call("climate", "left", "turn_off")
    assert hub.state("climate", "left").attributes["temperature"] == 19
    assert hub.state("climate", "right").attributes["temperature"] == 27
    assert hub.state("climate", "right").attributes["target_status"] == "saved"


@pytest.mark.parametrize("failure", ["SET LEFT 25", "SYSTEM ON"])
async def test_failed_start_keeps_saved_target_until_retry(hub, idle, report, failure):
    """A confirmed SET alone cannot consume the saved value with shared power off."""
    await hub.call("climate", "left", "set_temperature", temperature=25)
    broker = hub.entry.runtime_data.broker
    publish = broker.publish

    async def drop_confirmation(command, *, qos):
        if command == failure:
            attrs = hub.state("climate", "left").attributes
            assert attrs["target_status"] == "pending"
            assert attrs["pending_temperature_c"] == 25
            hub.auto_respond = False
            # Expire only the selected step without advancing the frozen clock.
            simulate.setattr(
                "custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0
            )
        await publish(command, qos=qos)

    with pytest.MonkeyPatch.context() as simulate:
        simulate.setattr(broker, "publish", drop_confirmation)
        with pytest.raises(HomeAssistantError) as error:
            await hub.call("climate", "left", "turn_on")
    assert error.value.translation_key == "unconfirmed"
    assert hub.commands[-1] == failure
    left = hub.state("climate", "left")
    assert left.state == "off"
    assert left.attributes["target_status"] == "failed"
    assert "pending_temperature_c" not in left.attributes
    assert left.attributes["temperature"] == 25

    # The hub can revert to a different target while the side is still off.
    hub.raw["tec"]["left"].update(control_enabled=False, setpoint=21)
    hub.auto_respond = True
    await report()
    assert hub.state("climate", "left").attributes["temperature"] == 25
    await hub.call("climate", "left", "turn_on")
    assert hub.commands[-2:] == ["SET LEFT 25", "SYSTEM ON"]
    assert hub.state("climate", "left").attributes["target_status"] == "reported"


async def test_reconnect_rejects_a_conflicting_live_target(hub, idle):
    await hub.call("climate", "left", "set_temperature", temperature=25)
    request = await pending(hub, hub.call("climate", "left", "turn_on"))
    hub.entry.runtime_data.offline()
    assert hub.state("climate", "left").state == "unavailable"
    hub.raw["system_state"] = "SYSTEM_ON"
    hub.raw["tec"]["left"].update(control_enabled=True, setpoint=23)
    hub.auto_respond = True
    hub.push()
    await rejected(request, "state_changed")
    assert hub.commands == ["SET LEFT 25"]
    assert hub.state("climate", "left").attributes["temperature"] == 23
    await hub.call("climate", "left", "turn_off")
    assert hub.state("climate", "left").attributes["temperature"] == 23


async def test_failed_adjustment_never_replaces_a_running_target(hub, report):
    await report()
    hub.auto_respond = False
    with (
        patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0),
        pytest.raises(HomeAssistantError) as error,
    ):
        await hub.call("climate", "left", "set_temperature", temperature=25)
    assert error.value.translation_key == "unconfirmed"
    assert hub.commands == ["SET LEFT 25"]
    left = hub.state("climate", "left")
    assert left.state == "heat_cool"
    assert left.attributes["target_status"] == "failed"
    assert "pending_temperature_c" not in left.attributes
    assert left.attributes["temperature"] == 22
    hub.raw["tec"]["left"]["setpoint"] = 23
    await report()
    assert hub.state("climate", "left").attributes["temperature"] == 23
    # A late confirmation reconciles the state without sending another command.
    hub.raw["tec"]["left"]["setpoint"] = 25
    await report()
    assert hub.state("climate", "left").attributes["temperature"] == 25
    assert hub.state("climate", "left").attributes["target_status"] == "reported"
    assert hub.commands == ["SET LEFT 25"]
