"""Scheduled power, exercised only with a frozen HA clock and simulated MQTT."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_runtime import BEDTIME, TOMORROW, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub

pytestmark = pytest.mark.freeze_time(BEDTIME)
DUE = BEDTIME + timedelta(minutes=1)


@pytest.fixture
async def idle(hass, hub, curves):
    hub.raw["system_state"] = "SYSTEM_OFF"
    for side in ("left", "right"):
        hub.raw["tec"][side]["control_enabled"] = False
    hub.push()
    await hass.async_block_till_done()
    return curves


async def arm(curves, side="left", target=19):
    await start(
        curves,
        side=side,
        mode="steps",
        points=((1, target), (2, 20), (3, 21), (-1, 23), (0, 22)),
    )


async def test_start_cold_hub_then_follow(hass, hub, idle, advance, mqtt_mock):
    await arm(idle)
    assert idle.view("left").next_at == DUE
    assert idle.view("left").attributes["status"] == "scheduled"
    assert idle.view("left").attributes["next_temperature"] == 19
    await advance(59)
    assert hub.commands == []
    await advance(1)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]
    assert hub.state("climate", "right").state == "off"
    # The hub initially confirms startup as PENDING_ON.
    assert idle.view("left").attributes["status"] == "starting"
    assert idle.view("left").next_at is None
    hub.raw["system_state"] = "SYSTEM_ON"
    hub.push()
    await hass.async_block_till_done()
    assert idle.view("left").phase == "bedtime"
    assert idle.view("left").next_at == DUE + timedelta(minutes=1)
    await advance(60)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON", "SET LEFT 20"]
    assert mqtt_mock.async_publish.call_count == len(hub.commands)
    assert all(c.args[2:] == (0, False) for c in mqtt_mock.async_publish.call_args_list)


@pytest.mark.parametrize("system", ["SYSTEM_ON", "PENDING_ON"])
async def test_start_never_reissues_hub_power(hass, hub, curves, advance, system):
    hub.raw["system_state"] = system
    hub.push()
    await hass.async_block_till_done()
    await arm(curves, "right", 24)
    await advance(60)
    assert hub.commands == ["SET RIGHT 24"]
    assert hub.raw["tec"]["left"] == {"control_enabled": True, "setpoint": 22}


@pytest.mark.parametrize("order", [("left", "right"), ("right", "left")])
async def test_simultaneous_start_sets_both_once(hass, hub, idle, advance, order):
    for side in order:
        await arm(idle, side, 24 if side == "right" else 19)
    await advance(60)
    assert hub.commands == ["SET BOTH 19 24", "SYSTEM ON"]
    hub.raw["system_state"] = "SYSTEM_ON"
    hub.push()
    await hass.async_block_till_done()
    assert all(idle.view(side).phase == "bedtime" for side in order)


@pytest.mark.parametrize("other", [True, None])
async def test_shared_power_does_not_start_unrequested_zone(
    hass, hub, idle, advance, other
):
    hub.raw["tec"]["right"]["control_enabled"] = other
    hub.push()
    await hass.async_block_till_done()
    await arm(idle)
    await advance(60)
    assert not hub.commands
    assert idle.view("left").attributes["status"] == "paused"


@pytest.mark.parametrize(
    "reason",
    ["fault", "safety", "water", "unknown_safety", "unknown_water", "unknown_fault"],
)
async def test_unattended_start_needs_complete_healthy_report(
    hass, hub, idle, advance, reason
):
    await arm(idle)
    if reason == "fault":
        hub.raw["errors"]["FAN"] = 1
    elif reason == "water":
        hub.raw["water"]["reservoir"] = 0
    elif reason == "safety":
        hub.raw["safetyOk"] = False
    else:
        hub.raw.pop(
            {
                "unknown_safety": "safetyOk",
                "unknown_water": "water",
                "unknown_fault": "errors",
            }[reason]
        )
    hub.push()
    await hass.async_block_till_done()
    await advance(60)
    assert not hub.commands
    assert idle.view("left").attributes["status"] == "paused"


@pytest.mark.parametrize("source", ["stop", "skip", "edit", "power_off"])
async def test_cancel_or_change_before_bedtime(hub, idle, advance, source):
    await arm(idle)
    if source == "edit":
        profile = idle.view("left").attributes["curve"]
        profile["points"][0]["time"] = "22:04"
        profile["points"][1]["time"] = "22:05"
        profile["points"][2]["time"] = "22:06"
        await idle.save("left", profile)
    elif source == "power_off":
        # Daytime off is independent of tonight's schedule.
        await hub.call("button", "turn_off_both", "press")
    else:
        await idle.control("left", source)
    await advance(60)
    if source == "power_off":
        assert hub.commands == ["CLEAR BOTH", "SET LEFT 19", "SYSTEM ON"]
    else:
        assert not hub.commands
        if source == "skip":
            assert idle.view("left").next_at == DUE + timedelta(days=1)
        if source == "edit":
            assert idle.view("left").next_at == BEDTIME + timedelta(minutes=4)


async def test_skip_expires_at_next_bedtime_when_off(hub, curves, advance):
    await start(
        curves, mode="steps", points=((3, 22), (4, 20), (5, 22), (1, 23), (2, 21))
    )
    await hub.call("climate", "left", "turn_off")
    assert curves.view("left").attributes["status"] == "skipped"
    await advance(179)
    assert hub.commands == ["CLEAR LEFT"]
    await advance(1)
    assert hub.commands == ["CLEAR LEFT", "SET LEFT 22"]
    assert curves.view("left").phase == "bedtime"


async def test_gap_before_bedtime_does_not_cancel_future_start(
    hass, hub, idle, advance, freezer
):
    await arm(idle)
    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    assert hub.state("climate", "left").state == "unavailable"
    assert idle.view("left").next_at == DUE
    hub.push()
    await hass.async_block_till_done()
    assert not hub.commands
    await advance(29)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]


async def test_reboot_during_gap_requires_resume(hass, hub, idle, advance):
    await arm(idle)
    hub.entry.runtime_data.offline()
    hub.raw["uptime_ms"] = 100
    hub.push()
    await hass.async_block_till_done()
    assert idle.view("left").attributes["status"] == "paused"
    await advance(60)
    assert not hub.commands
    await idle.control("left", "resume")
    assert idle.view("left").next_at == TOMORROW + timedelta(minutes=1)
    assert not hub.commands


async def test_reconnect_before_delayed_timer_starts_once(
    hass, hub, idle, advance, freezer
):
    await arm(idle)
    await advance(59)
    hub.entry.runtime_data.offline()
    freezer.tick(timedelta(seconds=2))
    # The reconnect report arrives before HA runs the overdue timer.
    hub.push()
    await hass.async_block_till_done()
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    assert idle.view("left").attributes["status"] == "starting"
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]


async def test_reconnect_during_start_confirms_power_without_repeating_it(
    hass, hub, idle, advance
):
    await arm(idle)
    await advance(60)
    assert hub.raw["system_state"] == "PENDING_ON"
    hub.entry.runtime_data.offline()
    hub.raw["system_state"] = "SYSTEM_ON"
    hub.push()
    await hass.async_block_till_done()
    await advance(60)
    assert idle.view("left").attributes["status"] == "following"
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON", "SET LEFT 20"]


@pytest.mark.parametrize("gap", [26, 61])
async def test_bedtime_during_silence_has_a_limited_window(
    hass, hub, idle, advance, freezer, gap
):
    await arm(idle)
    await advance(35)
    freezer.tick(timedelta(seconds=gap))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    hub.push()
    await hass.async_block_till_done()
    if gap < 60:
        assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]
        return
    await advance(135)
    assert not hub.commands
    assert hub.state("climate", "left").state == "off"


@pytest.mark.parametrize(
    "reason",
    [
        "stop",
        "skip",
        "other_enabled",
        "safety",
        "no_confirmation",
        "manual_off",
        "late",
    ],
)
async def test_revalidate_between_target_and_power(
    hass, hub, idle, advance, reason, freezer
):
    await arm(idle)
    bed = hub.entry.runtime_data
    user = []

    async def publish(command, *, qos):
        hub.commands.append(command)
        if command.startswith("CLEAR"):
            hub.raw["tec"]["left"]["control_enabled"] = False
            hub.push()
            return
        assert command == "SET LEFT 19" and qos == 0
        if reason == "no_confirmation":
            return
        hub.raw["tec"]["left"].update(control_enabled=True, setpoint=19)
        if reason == "other_enabled":
            hub.raw["tec"]["right"]["control_enabled"] = True
        if reason == "safety":
            hub.raw["safetyOk"] = False
        if reason in {"stop", "skip"}:
            await idle.control("left", reason)
        if reason == "manual_off":
            user.append(asyncio.create_task(bed.clear("left")))
        if reason == "late":
            freezer.tick(timedelta(seconds=61))
        hub.push()
        await asyncio.sleep(0)

    with (
        patch.object(bed.broker, "publish", publish),
        patch(
            "custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT",
            0 if reason == "no_confirmation" else 5,
        ),
    ):
        await advance(60)
        if user:
            await asyncio.gather(*user)
    expected = ["SET LEFT 19"]
    if reason == "manual_off":
        expected.append("CLEAR LEFT")
    assert hub.commands == expected
    if reason in {"stop", "skip"}:
        # SET succeeded before cancellation. A later manual request on the
        # other side must not also start the canceled zone.
        left = hub.state("climate", "left")
        assert left.state == "off" and left.attributes["control_enabled"] is True
        with pytest.raises(HomeAssistantError) as err:
            await bed.set_targets({"right": 23})
        assert err.value.translation_key == "other_side_enabled"
        assert hub.commands == expected
        await bed.clear()
        assert hub.state("climate", "left").attributes["control_enabled"] is False
        await bed.set_targets({"right": 23})
        assert hub.commands[-3:] == ["CLEAR BOTH", "SET RIGHT 23", "SYSTEM ON"]


async def test_queued_start_loses_to_manual_shutoff(hass, hub, idle, advance, freezer):
    await arm(idle)
    await advance(59)
    bed = hub.entry.runtime_data
    hub.auto_respond = False
    busy = asyncio.create_task(bed.set_quiet(True))
    await hub.command_received.wait()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    user = asyncio.create_task(bed.clear())
    await asyncio.sleep(0)
    hub.raw["fans"]["quiet_mode"] = True
    hub.auto_respond = True
    hub.push()
    await asyncio.gather(busy, user)
    await hass.async_block_till_done()
    assert hub.commands == ["FAN QUIET ON", "CLEAR BOTH"]


async def test_hub_shutoff_cancels_queued_start_of_idle_side(
    hass, hub, curves, advance, freezer
):
    await arm(curves, "right")
    await advance(59)
    bed = hub.entry.runtime_data
    hub.auto_respond = False
    busy = asyncio.create_task(bed.set_quiet(True))
    await hub.command_received.wait()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    # An external shutdown while the right-side timer waits for the command lock.
    hub.raw["system_state"] = "SYSTEM_OFF"
    hub.raw["tec"]["left"]["control_enabled"] = False
    hub.raw["fans"]["quiet_mode"] = True
    hub.auto_respond = True
    hub.push()
    await busy
    await hass.async_block_till_done()
    assert hub.commands == ["FAN QUIET ON"]
    assert curves.view("right").next_at == DUE + timedelta(days=1)
