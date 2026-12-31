"""Drive automatic whole-bed power with real HA timers and simulated MQTT."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_bedtime import arm
from test_curve_runtime import BEDTIME, start
from test_curve_runtime import curves as curves
from test_homeassistant import SERIAL, Hub, sensor
from test_homeassistant import hub as hub

from custom_components.orion_sleep_local.const import (
    CONF_AUTO_OFF_DELAY,
    CONF_FOLLOW_OCCUPANCY,
    CONF_SWAP_SLEEP_SENSORS,
    DOMAIN,
)

pytestmark = pytest.mark.freeze_time(BEDTIME)


async def set_delay(hub, seconds):
    """Submit the per-bed delay through the actual options form."""
    flow = hub.hass.config_entries.options
    form = await flow.async_init(hub.entry.entry_id)
    result = await flow.async_configure(form["flow_id"], {CONF_AUTO_OFF_DELAY: seconds})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hub.hass.async_block_till_done()


async def enable(hub, delay=None):
    if delay is not None:
        await set_delay(hub, delay)
    await hub.call("switch", "follow_occupancy", "turn_on")


@pytest.fixture
def report(hass, hub, freezer):
    """Advance both sensor clocks and fire any one-shot timers that are due."""
    tick = 0

    async def push(left=5, right=5, *, after=1):
        nonlocal tick
        tick += 1
        freezer.tick(timedelta(seconds=after))
        hub.raw["sensors"] = {
            "sensor1": sensor(tick, left),
            "sensor2": sensor(tick, right),
        }
        hub.push()
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()

    return push


async def depart(report):
    await report(0)
    await report(0, after=3)
    await report()


async def arrive(report):
    await report()
    await report()
    await report(0)
    await report(0, after=3)


def idle(hub):
    hub.raw["system_state"] = "SYSTEM_OFF"
    for side in ("left", "right"):
        hub.raw["tec"][side]["control_enabled"] = False


async def test_new_bed_follows_occupancy_and_remembers_turning_it_off(hass, mqtt_mock):
    """Create a bed through HA, including the live switch and a real reload."""
    bed = Hub(hass)
    flow = hass.config_entries.flow
    menu = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    form = await flow.async_configure(menu["flow_id"], {"next_step_id": "shared"})
    hass.loop.call_soon(bed.push)
    result = await flow.async_configure(form["flow_id"], {"serial": SERIAL})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    bed.entry = result["result"]
    await hass.async_block_till_done()
    try:
        switch = bed.state("switch", "follow_occupancy")
        assert switch.state == "on"
        assert switch.attributes[CONF_AUTO_OFF_DELAY] == 30
        await bed.call("switch", "follow_occupancy", "turn_off")
        assert bed.entry.options[CONF_FOLLOW_OCCUPANCY] is False
        assert await hass.config_entries.async_reload(bed.entry.entry_id)
        assert bed.state("switch", "follow_occupancy").state == "off"
        mqtt_mock.async_publish.assert_not_called()
    finally:
        await hass.config_entries.async_unload(bed.entry.entry_id)


async def test_existing_bed_without_saved_choice_stays_off(hass, hub, report):
    flow = hass.config_entries.options
    form = await flow.async_init(hub.entry.entry_id)
    assert form["data_schema"]({}) == {
        CONF_SWAP_SLEEP_SENSORS: False,
        CONF_AUTO_OFF_DELAY: 30,
    }
    state = hub.state("switch", "follow_occupancy")
    assert state.state == "off"
    assert state.attributes["friendly_name"] == "Test bed Follow occupancy"
    assert state.attributes[CONF_AUTO_OFF_DELAY] == 30
    await depart(report)
    for _ in range(4):
        await report(after=10)
    idle(hub)
    await arrive(report)
    assert not hub.commands
    result = await flow.async_configure(form["flow_id"], {CONF_AUTO_OFF_DELAY: 1.5})
    assert result["errors"] == {CONF_AUTO_OFF_DELAY: "whole_seconds"}
    assert not hub.entry.options


async def test_native_toggle_cancels_shutoff_without_changing_power(hub, report):
    """HA can manage the whole-bed switch without a dashboard connected."""
    await hub.call("switch", "follow_occupancy", "toggle")
    assert hub.state("switch", "follow_occupancy").state == "on"
    assert hub.entry.options[CONF_FOLLOW_OCCUPANCY] is True
    await depart(report)
    await report(after=10)
    await hub.call("switch", "follow_occupancy", "toggle")
    assert hub.state("switch", "follow_occupancy").state == "off"
    assert hub.entry.options[CONF_FOLLOW_OCCUPANCY] is False
    for _ in range(3):
        await report(after=10)
    assert not hub.commands


async def test_switch_survives_open_options_dialog_and_reload(hass, hub, report):
    """Saving the delay and sensor mapping must preserve a newer switch change."""
    flow = hass.config_entries.options
    form = await flow.async_init(hub.entry.entry_id)
    await enable(hub)
    assert hub.state("switch", "follow_occupancy").state == "on"
    await flow.async_configure(
        form["flow_id"], {CONF_AUTO_OFF_DELAY: 6, CONF_SWAP_SLEEP_SENSORS: True}
    )
    await hass.async_block_till_done()
    assert hub.entry.options[CONF_FOLLOW_OCCUPANCY] is True
    assert hub.state("switch", "follow_occupancy").attributes[CONF_AUTO_OFF_DELAY] == 6
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    assert hub.state("switch", "follow_occupancy").state == "on"
    await report()
    await report(after=7)
    await hub.call("switch", "follow_occupancy", "turn_off")
    assert hub.state("switch", "follow_occupancy").state == "off"
    assert hub.entry.options[CONF_SWAP_SLEEP_SENSORS] is True
    assert hub.entry.options[CONF_AUTO_OFF_DELAY] == 6
    assert not hub.commands


@pytest.mark.parametrize("system", ["SYSTEM_OFF", "SYSTEM_ON"])
async def test_first_arrival_restores_reported_targets_once(
    hub, report, mqtt_mock, system
):
    idle(hub)
    hub.raw["system_state"] = system
    hub.raw["tec"]["left"]["setpoint"] = 24.5
    hub.raw["tec"]["right"]["setpoint"] = 29.75
    await enable(hub)
    await report()
    await report()
    await report(5, 0)
    await report(5, 0, after=2)
    assert not hub.commands
    await report(5, 0)
    expected = ["SET BOTH 24.5 29.75"]
    if system == "SYSTEM_OFF":
        expected.append("SYSTEM ON")
    assert hub.commands == expected
    assert all(c.args[2:] == (0, False) for c in mqtt_mock.async_publish.call_args_list)
    hub.raw["system_state"] = "SYSTEM_ON"
    await report(0, 0)
    await report(0, 0, after=3)
    assert hub.commands == expected
    await hub.call("button", "turn_off_both", "press")
    await report(0, 0)
    await report(0, 0, after=5)
    assert hub.commands == [*expected, "CLEAR BOTH"]


async def test_whole_bed_round_trip(hub, report):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=4)
    await report(0)
    await hub.call("climate", "left", "set_temperature", temperature=19.5)
    await hub.call("climate", "right", "set_temperature", temperature=27)
    await depart(report)
    await report(after=4)
    assert hub.commands == ["SET LEFT 19.5", "SET RIGHT 27", "CLEAR BOTH"]
    idle(hub)
    await arrive(report)
    assert hub.commands[3:] == ["SET BOTH 19.5 27", "SYSTEM ON"]


@pytest.mark.parametrize(
    "source", ["startup", "reconnect", "enable", "already_running"]
)
async def test_no_unrequested_start(hub, report, source):
    if source != "already_running":
        idle(hub)
    if source != "enable":
        await enable(hub)
    if source == "reconnect":
        await report()
        await report()
        hub.entry.runtime_data.offline()
    if source == "already_running":
        await arrive(report)
    await report(0)
    await report(0, after=3)
    if source == "enable":
        await enable(hub)
    await report(0)
    assert not hub.commands


@pytest.mark.parametrize(
    "block", ["fault", "safety", "water", "missing", "invalid_target", "unknown_zone"]
)
async def test_unattended_start_requires_safe_fresh_targets(hub, report, block):
    idle(hub)
    await enable(hub)
    if block == "fault":
        hub.raw["errors"]["FAN"] = 1
    elif block == "safety":
        hub.raw["safetyOk"] = False
    elif block == "water":
        hub.raw["water"]["reservoir"] = 0
    elif block == "missing":
        hub.raw.pop("safetyOk")
    elif block == "invalid_target":
        hub.raw["tec"]["right"]["setpoint"] = 0
    else:
        hub.raw["tec"]["left"].pop("control_enabled")
    await arrive(report)
    assert not hub.commands
    hub.raw.update(errors={"FAN": 0}, safetyOk=True)
    hub.raw["water"]["reservoir"] = 1
    idle(hub)
    hub.raw["tec"]["right"]["setpoint"] = 26
    await report(0)
    assert not hub.commands  # No delayed retry after the arrival has passed.


async def test_departure_before_target_confirmation_prevents_start(
    hass, hub, report, freezer
):
    idle(hub)
    await enable(hub)
    await report()
    await report()
    await report(0)
    hub.auto_respond = False
    freezer.tick(timedelta(seconds=3))
    hub.raw["sensors"]["sensor1"] = sensor(4, 0)
    hub.push()
    await asyncio.wait_for(hub.command_received.wait(), 2)
    for side in ("left", "right"):
        hub.raw["tec"][side]["control_enabled"] = True
    hub.auto_respond = True
    hub.raw["sensors"]["sensor1"] = sensor(5, 5)
    hub.push()
    await hass.async_block_till_done()
    # Disarm only the controls enabled by our interrupted SET. Otherwise a
    # later single-side bedtime could accidentally start the other side.
    assert hub.commands == ["SET BOTH 22 24", "CLEAR BOTH"]
    assert all(not zone["control_enabled"] for zone in hub.raw["tec"].values())


async def test_departure_during_system_on_confirmation(hass, hub, report):
    idle(hub)
    await enable(hub, delay=5)
    broker = hub.entry.runtime_data.broker
    original = broker.publish

    async def publish(command, *, qos):
        if command == "SYSTEM ON":
            hub.auto_respond = False
        await original(command, qos=qos)
        if command == "SYSTEM ON":
            hub.raw["sensors"]["sensor1"] = sensor(5, 5)
            hub.push()
            await asyncio.sleep(0)
            hub.auto_respond = True
            hub.raw["system_state"] = "PENDING_ON"
            hub.push()

    with patch.object(broker, "publish", publish):
        await arrive(report)
    await report(after=5)
    assert hub.commands == ["SET BOTH 22 24", "SYSTEM ON", "CLEAR BOTH"]


async def test_return_during_shutoff_confirmation(hub, report, freezer):
    await enable(hub, delay=5)
    await depart(report)
    broker = hub.entry.runtime_data.broker
    original = broker.publish

    async def publish(command, *, qos):
        if command == "CLEAR BOTH":
            hub.auto_respond = False
        await original(command, qos=qos)
        if command == "CLEAR BOTH":
            hub.raw["sensors"]["sensor1"] = sensor(5, 0)
            hub.push()
            await asyncio.sleep(0)
            freezer.tick(timedelta(seconds=3))
            hub.raw["sensors"]["sensor1"] = sensor(6, 0)
            hub.push()
            await asyncio.sleep(0)
            hub.auto_respond = True
            idle(hub)
            hub.push()

    with patch.object(broker, "publish", publish):
        await report(after=5)
    assert hub.commands == ["CLEAR BOTH", "SET BOTH 22 24", "SYSTEM ON"]


async def test_off_after_last_departure_once(hass, hub, report, freezer):
    await enable(hub)
    hub.raw["tec"]["right"]["control_enabled"] = True
    await report(0, 0)
    await report(0, 0, after=3)
    for _ in range(4):
        await report(5, 0, after=10)
    assert not hub.commands
    await report()
    await report(after=10)
    await report(after=10)
    await report(after=9)
    assert not hub.commands
    # At 30 s, no new MQTT report is needed to trigger the command.
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    assert hub.commands == ["CLEAR BOTH"]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "right").state == "off"
    for _ in range(4):
        await report(after=10)
    assert hub.commands == ["CLEAR BOTH"]


@pytest.mark.parametrize("which", ["left", "right"])
async def test_early_return_cancels_before_sensor_confirmation(hub, report, which):
    await enable(hub, delay=5)
    await depart(report)
    codes = (0, 5) if which == "left" else (5, 0)
    await report(*codes, after=4)
    assert hub.state("binary_sensor", f"{which}_occupancy").state == "off"
    await report(*codes)
    await report(*codes, after=2)
    assert not hub.commands
    await report()
    await report(after=5)
    assert hub.commands == ["CLEAR BOTH"]


async def test_short_pulse_requires_another_full_empty_period(hub, report):
    await enable(hub, delay=5)
    await depart(report)
    await report(5, 0, after=4)
    await report()
    await report(after=4)
    assert not hub.commands
    await report()
    assert hub.commands == ["CLEAR BOTH"]


async def test_manual_target_cancels_shutoff(hub, report):
    await enable(hub, delay=5)
    await depart(report)
    await hub.call("climate", "right", "set_temperature", temperature=18.5)
    await report(after=5)
    assert hub.commands == ["SET RIGHT 18.5"]


@pytest.mark.parametrize(
    "reason",
    ["unknown", "stale", "reboot", "disconnect", "disabled", "delay", "power"],
)
async def test_timer_cancellation_is_final(hass, hub, report, freezer, reason):
    await enable(hub, delay=20)
    await depart(report)
    if reason == "unknown":
        await report(5, 1)
    elif reason == "stale":
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()
    elif reason == "reboot":
        hub.raw["uptime_ms"] = 1
    elif reason == "disconnect":
        hub.entry.runtime_data.offline()
    elif reason == "disabled":
        await hub.call("switch", "follow_occupancy", "turn_off")
        await enable(hub)  # Re-enabling cannot revive the canceled timer.
    elif reason == "delay":
        await set_delay(hub, 5)
    else:
        hub.raw["tec"]["left"]["control_enabled"] = False
        await report()
        hub.raw["tec"]["left"]["control_enabled"] = True
    await report()
    await report()
    await report(after=10)
    await report(after=10)
    assert not hub.commands


async def test_return_while_waiting_for_broker_lock(hass, hub, report, freezer):
    await enable(hub, delay=5)
    await depart(report)
    await report(after=4)
    hub.auto_respond = False
    busy = asyncio.create_task(hub.entry.runtime_data.set_quiet(True))
    await hub.command_received.wait()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    hub.raw["sensors"]["sensor2"] = sensor(5, 0)
    hub.raw["fans"]["quiet_mode"] = True
    hub.auto_respond = True
    hub.push()
    await busy
    await hass.async_block_till_done()
    assert hub.commands == ["FAN QUIET ON"]


async def test_empty_bed_still_starts_on_schedule(hub, report, curves):
    idle(hub)
    await enable(hub, delay=5)
    await report(after=0)
    await arm(curves, "right", 21)
    for _ in range(6):
        await report(after=10)
    assert hub.commands == ["SET RIGHT 21", "SYSTEM ON"]
    hub.raw["system_state"] = "SYSTEM_ON"
    await report()
    await report(after=6)
    await arrive(report)
    assert hub.commands == ["SET RIGHT 21", "SYSTEM ON"]
    assert curves.view("right").attributes["status"] == "following"


async def test_an_unrelated_curve_update_preserves_timer(hub, report, curves):
    await enable(hub, delay=5)
    await depart(report)
    await report(after=3)
    await arm(curves, "right", 21)
    saved = hub.entry.options["temperature_curves"]
    await enable(hub)  # Idempotent turn_on leaves the original deadline in place.
    await report(after=2)
    assert hub.commands == ["CLEAR BOTH"]
    assert curves.view("right").attributes["status"] == "scheduled"
    await hub.call("switch", "follow_occupancy", "turn_off")
    assert hub.entry.options["temperature_curves"] == saved


async def test_curve_prevents_shutoff_until_wake(hub, report, curves):
    await enable(hub, delay=5)
    await start(curves, mode="steps")
    await depart(report)
    for _ in range(17):
        await report(after=10)
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21"]
    await report(after=5)
    assert hub.commands[-1] == "SET LEFT 23"
    await report(after=4)
    assert "CLEAR BOTH" not in hub.commands
    await report()
    assert hub.commands[-1] == "CLEAR BOTH"
    assert curves.view("left").attributes["status"] == "scheduled"


@pytest.mark.parametrize("offset", [-1, 0, 5])
async def test_bedtime_overrides_pending_shutoff(hub, report, curves, offset):
    await enable(hub, delay=10)
    for _ in range(4):
        await report(0, after=10)
    await report(0, after=5)
    # Register the curve after the shutoff timer, even for an exact tie.
    await report(after=5 + offset)
    await arm(curves, "left", 19)
    if offset < 0:
        await report(after=10)
        assert not hub.commands
    await report(after=1 if offset < 0 else 10 - offset)
    await report(after=5)
    assert hub.commands == ["SET LEFT 19"]
    assert curves.view("left").attributes["status"] == "following"


async def test_later_wake_time_controls_whole_bed(hub, report, curves):
    hub.raw["tec"]["right"].update(control_enabled=True, setpoint=22)
    await report(0, after=0)
    await enable(hub, delay=5)
    await start(curves, mode="steps")
    await start(
        curves,
        side="right",
        mode="steps",
        points=((0, 22), (1, 21), (2, 20), (4, 24), (5, 24)),
    )
    await depart(report)
    for _ in range(23):
        await report(after=10)
    assert curves.view("left").attributes["status"] == "waiting"
    assert curves.view("right").attributes["status"] == "following"
    await report(after=5)
    assert "CLEAR BOTH" not in hub.commands
    assert hub.commands[-1] == "SET RIGHT 24"
    await report(after=5)
    assert hub.commands[-1] == "CLEAR BOTH"
