"""Drive independent occupancy power with real HA timers and simulated MQTT."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_bedtime import arm
from test_curve_runtime import BEDTIME, start
from test_curve_runtime import curves as curves
from test_homeassistant import _set_sensor_swap, sensor
from test_homeassistant import hub as hub
from test_homeassistant import paired_hub as paired_hub

from custom_components.orion_sleep_local.const import (
    CONF_AUTO_OFF_DELAY,
    CONF_FOLLOW_OCCUPANCY,
    CONF_SWAP_SLEEP_SENSORS,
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
        # Staggered arrivals represent two sleepers with distinct signals.
        hub.raw["sensors"]["sensor2"][15:17] = [84, 21]
        hub.push()
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()

    return push


async def depart(report, side="left"):
    """Leave the indicated Orion climate zone, seen from the sleeper's view."""
    codes = (5, 0) if side == "left" else (0, 5)
    await report(*codes)
    await report(*codes, after=3)
    await report()


async def arrive(report, side="left"):
    codes = (5, 0) if side == "left" else (0, 5)
    await report()
    await report()
    await report(*codes)
    await report(*codes, after=3)


async def both_arrive(report):
    """Two distinct arrivals from a known empty baseline."""
    await report(after=0)
    await report(after=0)
    await report(0, 0)
    await report(0, 0, after=3)


def idle(hub):
    hub.raw["system_state"] = "SYSTEM_OFF"
    for side in ("left", "right"):
        hub.raw["tec"][side]["control_enabled"] = False


async def test_new_bed_follows_occupancy_and_remembers_turning_it_off(
    hass, mqtt_mock, paired_hub, snapshot
):
    """Create a bed through HA, including the live switch and a real reload."""
    bed = paired_hub
    switch = bed.state("switch", "follow_occupancy")
    assert switch.state == "on"
    assert switch.attributes[CONF_AUTO_OFF_DELAY] == 30
    assert bed.entry == snapshot(name="paired")
    assert switch == snapshot(name="follow-occupancy")
    await bed.call("switch", "follow_occupancy", "turn_off")
    assert bed.entry.options[CONF_FOLLOW_OCCUPANCY] is False
    assert await hass.config_entries.async_reload(bed.entry.entry_id)
    assert bed.state("switch", "follow_occupancy").state == "off"
    mqtt_mock.async_publish.assert_not_called()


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


@pytest.mark.parametrize("swapped", [False, True])
@pytest.mark.parametrize(
    ("pillow", "zone", "target"), [("left", "right", 24), ("right", "left", 22)]
)
async def test_power_tracks_the_zone_below_each_pillow(
    hass, hub, report, swapped, pillow, zone, target
):
    """Sensor wiring changes both the HA reading and the physical zone it drives."""
    idle(hub)
    await enable(hub, delay=5)
    if swapped:
        await _set_sensor_swap(hass, hub, True)
    codes = (0, 5) if (pillow == "left") != swapped else (5, 0)
    await report()
    await report()
    await report(*codes)
    await report(*codes, after=3)
    assert hub.state("binary_sensor", f"{pillow}_occupancy").state == "on"
    assert hub.state("binary_sensor", f"{zone}_occupancy").state == "off"
    assert hub.state("climate", zone).state == "heat_cool"
    assert hub.state("climate", pillow).state == "off"
    await report()
    await report(after=5)
    assert hub.commands == [
        f"SET {zone.upper()} {target}",
        "SYSTEM ON",
        f"CLEAR {zone.upper()}",
    ]


async def test_remap_cancels_old_countdown_without_faking_arrival(hass, hub, report):
    await enable(hub, delay=5)
    await depart(report)
    await _set_sensor_swap(hass, hub, True)
    await report(after=6)
    assert not hub.commands
    await report(0, 5)
    await report(0, 5, after=3)  # Now sensor 1 belongs to the running left zone.
    await _set_sensor_swap(hass, hub, False)
    await report(0, 5, after=6)
    assert hub.state("binary_sensor", "left_occupancy").state == "on"
    assert not hub.commands


async def test_simultaneous_arrivals_share_one_start_but_separate_shutoffs(hub, report):
    idle(hub)
    await enable(hub, delay=5)
    await both_arrive(report)
    assert hub.commands == ["SET LEFT 22", "SYSTEM ON", "SET RIGHT 24"]
    await report()
    await report(0, 5, after=4)
    await report(0, 5)
    assert hub.commands[3:] == ["CLEAR LEFT"]
    await report(0, 5, after=2)
    assert hub.state("climate", "right").state == "heat_cool"
    await report()
    await report(after=5)
    assert hub.commands[3:] == ["CLEAR LEFT", "CLEAR RIGHT"]


@pytest.mark.parametrize("unknown", ["code", "timeout"])
async def test_uncertain_pad_cancels_only_its_own_timer(
    hass, hub, report, freezer, unknown
):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=20)
    await both_arrive(report)
    await report()
    if unknown == "code":
        await report(5, 1, after=10)
        await report(after=10)
    else:
        # Only sensor 1 advances, while sensor 2 stays frozen.
        for tick in (6, 7):
            freezer.tick(timedelta(seconds=10))
            hub.raw["sensors"]["sensor1"] = sensor(tick, 5)
            hub.push()
            async_fire_time_changed_exact(hass)
            await hass.async_block_till_done()
        assert hub.state("binary_sensor", "right_occupancy").state == "unavailable"
    assert hub.commands == ["CLEAR RIGHT"]
    assert hub.state("climate", "left").state == "heat_cool"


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
    expected = ["SET LEFT 24.5"]
    if system == "SYSTEM_OFF":
        expected.append("SYSTEM ON")
    assert hub.commands == expected
    assert hub.state("climate", "right").state == "off"
    assert all(c.args[2:] == (0, False) for c in mqtt_mock.async_publish.call_args_list)
    hub.raw["system_state"] = "SYSTEM_ON"
    await report(0, 0)
    await report(0, 0, after=3)
    expected.append("SET RIGHT 29.75")
    assert hub.commands == expected
    await hub.call("button", "turn_off_both", "press")
    await report(0, 0)
    await report(0, 0, after=5)
    assert hub.commands == [*expected, "CLEAR BOTH"]


async def test_one_side_round_trip_preserves_running_neighbor(hub, report):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=4)
    await report(5, 0)
    await hub.call("climate", "left", "set_temperature", temperature=19.5)
    await hub.call("climate", "right", "set_temperature", temperature=27)
    await depart(report)
    await report(after=4)
    assert hub.commands == ["SET LEFT 19.5", "SET RIGHT 27", "CLEAR LEFT"]
    assert hub.state("climate", "right").state == "heat_cool"
    await arrive(report)
    assert hub.commands[3:] == ["SET LEFT 19.5"]
    assert hub.state("climate", "right").attributes["temperature"] == 27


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
    await report(5, 0)
    await report(5, 0, after=3)
    if source == "enable":
        await enable(hub)
    await report(5, 0)
    assert not hub.commands


@pytest.mark.parametrize(
    "block",
    [
        "fault",
        "safety",
        "water",
        "missing",
        "invalid_target",
        "unknown_zone",
        "other_enabled",
        "other_unknown",
    ],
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
        hub.raw["tec"]["left"]["setpoint"] = 0
    elif block == "other_enabled":
        hub.raw["tec"]["right"]["control_enabled"] = True
    elif block == "other_unknown":
        hub.raw["tec"]["right"].pop("control_enabled")
    else:
        hub.raw["tec"]["left"].pop("control_enabled")
    await arrive(report)
    assert not hub.commands
    hub.raw.update(errors={"FAN": 0}, safetyOk=True)
    hub.raw["water"]["reservoir"] = 1
    idle(hub)
    hub.raw["tec"]["left"]["setpoint"] = 26
    await report(5, 0)
    assert not hub.commands  # No delayed retry after the arrival has passed.


async def test_invalid_neighbor_target_does_not_block_valid_start(hub, report):
    idle(hub)
    hub.raw["tec"]["right"]["setpoint"] = 0
    await enable(hub)
    await arrive(report)
    assert hub.commands == ["SET LEFT 22", "SYSTEM ON"]
    assert hub.state("climate", "right").state == "off"


async def test_departure_before_target_confirmation_prevents_start(
    hass, hub, report, freezer
):
    idle(hub)
    await enable(hub)
    await report()
    await report()
    await report(5, 0)
    hub.auto_respond = False
    freezer.tick(timedelta(seconds=3))
    hub.raw["sensors"]["sensor2"] = sensor(4, 0)
    hub.push()
    await asyncio.wait_for(hub.command_received.wait(), 2)
    hub.raw["tec"]["left"]["control_enabled"] = True
    hub.auto_respond = True
    hub.raw["sensors"]["sensor2"] = sensor(5, 5)
    hub.push()
    await hass.async_block_till_done()
    # Disarm only the controls enabled by our interrupted SET. Otherwise a
    # later single-side bedtime could accidentally start the other side.
    assert hub.commands == ["SET LEFT 22", "CLEAR LEFT"]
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
            hub.raw["sensors"]["sensor2"] = sensor(5, 5)
            hub.push()
            await asyncio.sleep(0)
            hub.auto_respond = True
            hub.raw["system_state"] = "PENDING_ON"
            hub.push()

    with patch.object(broker, "publish", publish):
        await arrive(report)
    await report(after=5)
    assert hub.commands == ["SET LEFT 22", "SYSTEM ON", "CLEAR LEFT"]


async def test_return_during_shutoff_confirmation(hub, report, freezer):
    await enable(hub, delay=5)
    await depart(report)
    broker = hub.entry.runtime_data.broker
    original = broker.publish

    async def publish(command, *, qos):
        if command == "CLEAR LEFT":
            hub.auto_respond = False
        await original(command, qos=qos)
        if command == "CLEAR LEFT":
            hub.raw["sensors"]["sensor2"] = sensor(5, 0)
            hub.push()
            await asyncio.sleep(0)
            freezer.tick(timedelta(seconds=3))
            hub.raw["sensors"]["sensor2"] = sensor(6, 0)
            hub.push()
            await asyncio.sleep(0)
            hub.auto_respond = True
            idle(hub)
            hub.push()

    with patch.object(broker, "publish", publish):
        await report(after=5)
    assert hub.commands == ["CLEAR LEFT", "SET LEFT 22", "SYSTEM ON"]


async def test_each_departure_starts_a_separate_default_timer(
    hass, hub, report, freezer
):
    await enable(hub)
    hub.raw["tec"]["right"]["control_enabled"] = True
    await both_arrive(report)
    for _ in range(4):
        await report(5, 0, after=10)
    assert hub.commands == ["CLEAR RIGHT"]
    assert hub.state("climate", "left").state == "heat_cool"
    assert hub.state("climate", "right").state == "off"
    await report()
    await report(after=10)
    await report(after=10)
    await report(after=9)
    assert hub.commands == ["CLEAR RIGHT"]
    # At 30 s, no new MQTT report is needed to trigger the command.
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    assert hub.commands == ["CLEAR RIGHT", "CLEAR LEFT"]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "right").state == "off"
    for _ in range(4):
        await report(after=10)
    assert hub.commands == ["CLEAR RIGHT", "CLEAR LEFT"]


@pytest.mark.parametrize("which", ["left", "right"])
async def test_early_return_cancels_before_sensor_confirmation(hub, report, which):
    zone = "right" if which == "left" else "left"
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=5)
    await depart(report, zone)
    codes = (0, 5) if which == "left" else (5, 0)
    await report(*codes, after=4)
    assert hub.state("binary_sensor", f"{which}_occupancy").state == "off"
    await report(*codes)
    await report(*codes, after=2)
    assert not hub.commands
    await report()
    await report(after=5)
    assert hub.commands == [f"CLEAR {zone.upper()}"]


async def test_short_pulse_requires_another_full_empty_period(hub, report):
    await enable(hub, delay=5)
    await depart(report)
    await report(5, 0, after=4)
    await report()
    await report(after=4)
    assert not hub.commands
    await report()
    assert hub.commands == ["CLEAR LEFT"]


@pytest.mark.parametrize("side", ["left", "right"])
async def test_manual_target_only_cancels_its_own_shutoff(hub, report, side):
    await enable(hub, delay=5)
    await depart(report)
    await hub.call(
        "climate", side, "set_temperature", temperature=18.5, hvac_mode="heat_cool"
    )
    await report(after=5)
    assert hub.commands == [f"SET {side.upper()} 18.5"] + (
        ["CLEAR LEFT"] if side == "right" else []
    )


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
    await arrive(report, "right")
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
    assert hub.commands == ["CLEAR LEFT"]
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
    assert hub.commands[-1] == "CLEAR LEFT"
    await report(after=5)
    assert "CLEAR BOTH" not in hub.commands
    assert curves.view("left").attributes["status"] == "scheduled"


@pytest.mark.parametrize("offset", [-1, 0, 5])
async def test_bedtime_overrides_pending_shutoff(hub, report, curves, offset):
    await enable(hub, delay=10)
    for _ in range(4):
        await report(5, 0, after=10)
    await report(5, 0, after=5)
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


async def test_empty_bed_daytime_follows_each_wake_time(hub, report, curves):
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
    assert curves.view("left").attributes["status"] == "scheduled"
    assert curves.view("right").attributes["status"] == "following"
    await report(after=5)
    assert "CLEAR BOTH" not in hub.commands
    assert hub.commands[-1] == "CLEAR RIGHT"
    await report(after=5)
    assert "CLEAR BOTH" not in hub.commands


async def test_active_schedule_does_not_block_neighbors_arrival_or_departure(
    hub, report, curves
):
    await enable(hub, delay=5)
    await start(curves, mode="steps")
    await arrive(report, "right")
    assert hub.commands == ["SET RIGHT 24"]
    await report()
    await report(after=5)
    assert hub.commands == ["SET RIGHT 24", "CLEAR RIGHT"]
    assert hub.state("climate", "left").state == "heat_cool"
    assert curves.view("left").attributes["active"]


@pytest.mark.parametrize("hold", [False, True])
async def test_first_wake_releases_only_its_own_departure(hub, report, curves, hold):
    """A pending countdown resumes at Wake-up while the other person sleeps."""
    hub.raw["tec"]["right"].update(control_enabled=True, setpoint=22)
    await report(after=0)
    await report(after=0)
    await report(0, 0, after=0)
    await enable(hub, delay=5)
    await start(
        curves, mode="steps", points=((0, 22), (1, 20), (2, 21), (3, 23), (5, 26))
    )
    await start(
        curves,
        side="right",
        mode="steps",
        points=((0, 22), (1, 21), (2, 20), (4, 24), (5, 25)),
    )
    if hold:
        await curves.control("left", "hold", until_cancelled=True)
    await report(0, 0, after=10)
    for _ in range(17):
        await report(0, 5, after=10)
    assert curves.view("left").attributes["daytime_pending"]
    assert curves.view("right").attributes["active"]
    await report(0, 5, after=4)
    assert "CLEAR LEFT" not in hub.commands
    await report(0, 5)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.state("climate", "left").attributes["temperature"] == (
        22 if hold else 26
    )
    assert hub.state("climate", "left").attributes["target_status"] == "saved"
    assert not curves.view("left").attributes["daytime_pending"]
    assert hub.state("climate", "right").state == "heat_cool"
    assert curves.view("right").attributes["active"]


async def test_failed_occupancy_shutoff_preserves_daytime_deadline(hub, report, curves):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=5)
    await start(
        curves, mode="steps", points=((0, 22), (1, 20), (2, 21), (3, 23), (4, 26))
    )
    for _ in range(23):
        await report(0, 0, after=10)
    await report(0, 5)
    hub.auto_respond = False
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0):
        await report(0, 5, after=5)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.state("climate", "left").state == "heat_cool"
    assert hub.state("climate", "left").attributes["temperature"] == 23
    assert curves.view("left").attributes["daytime_pending"]
    hub.auto_respond = True
    await report(0, 5, after=4)
    assert hub.commands[-2:] == ["CLEAR LEFT", "CLEAR LEFT"]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["temperature"] == 26


async def test_daytime_deadline_during_occupancy_clear_confirmation(
    hass, hub, report, curves, freezer
):
    """Crossing the deadline in flight must not lose the saved Daytime target."""
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=5)
    await start(
        curves, mode="steps", points=((0, 22), (1, 20), (2, 21), (3, 23), (4, 26))
    )
    for _ in range(23):
        await report(0, 0, after=10)
    await report(0, 5)
    assert curves.view("left").attributes["daytime_pending"]
    hub.auto_respond = False
    hub.command_received.clear()
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed_exact(hass)
    await asyncio.wait_for(hub.command_received.wait(), 2)
    assert hub.commands[-1] == "CLEAR LEFT"
    freezer.tick(timedelta(seconds=4))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    hub.raw["tec"]["left"]["control_enabled"] = False
    hub.auto_respond = True
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands.count("CLEAR LEFT") == 1
    assert hub.state("climate", "left").attributes["temperature"] == 26
    assert hub.state("climate", "right").state == "heat_cool"
