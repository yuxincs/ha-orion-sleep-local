"""Recover a bounded user request using only fresh simulated Orion reports."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_runtime import BEDTIME
from test_homeassistant import hub as hub

from custom_components.orion_sleep_local.const import DOMAIN, RECONNECT_WINDOW

pytestmark = pytest.mark.freeze_time(BEDTIME)


@pytest.fixture
async def bed(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    return hub.entry.runtime_data


async def pending(hub, command):
    hub.auto_respond = False
    hub.command_received.clear()
    request = asyncio.create_task(command)
    await asyncio.wait_for(hub.command_received.wait(), 2)
    return request


async def rejected(request, reason):
    with pytest.raises(HomeAssistantError) as error:
        await asyncio.wait_for(request, 2)
    assert error.value.translation_key == reason


@pytest.mark.parametrize("seconds", [7, 16, 32])
async def test_silence_then_live_report_retries_once(hass, hub, bed, freezer, seconds):
    request = await pending(hub, bed.set_targets({"left": 24}))
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    hub.push(retain=True)
    await asyncio.sleep(0)
    assert not request.done()
    assert hub.commands == ["SET LEFT 24"]
    hub.auto_respond = True
    hub.push()
    await asyncio.wait_for(request, 2)
    assert hub.commands == ["SET LEFT 24"] * 2


@pytest.mark.parametrize("off", [True, False])
async def test_new_manual_request_replaces_pending_target(hub, bed, off):
    old = await pending(hub, bed.set_targets({"left": 21}))
    bed.offline()
    newer = asyncio.create_task(bed.clear() if off else bed.set_targets({"left": 25}))
    await asyncio.sleep(0)
    await rejected(old, "state_changed")
    # The first write actually succeeded before connectivity was lost.
    hub.raw["tec"]["left"]["setpoint"] = 21
    hub.auto_respond = True
    hub.push()
    await asyncio.wait_for(newer, 2)
    assert hub.commands == ["SET LEFT 21", "CLEAR BOTH" if off else "SET LEFT 25"]


async def test_confirmation_timeout_waits_for_return_even_after_an_intermediate_report(
    hass, hub, bed, freezer
):
    request = await pending(hub, bed.set_targets({"left": 20}))
    # A report in transit still had the old target. The link then goes
    # quiet through the 15-second confirmation timeout.
    hub.push()
    await asyncio.sleep(0)
    freezer.tick(timedelta(seconds=16))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert hub.commands == ["SET LEFT 20"]
    assert not request.done()
    hub.auto_respond = True
    hub.push()
    await asyncio.wait_for(request, 2)
    assert hub.commands == ["SET LEFT 20", "SET LEFT 20"]


@pytest.mark.parametrize(
    "reason", ["fault", "shutdown", "cleared", "changed", "water", "missing"]
)
async def test_recovery_never_overrides_unexpected_state(hub, bed, reason):
    request = await pending(hub, bed.set_targets({"left": 24}))
    bed.offline()
    if reason == "fault":
        hub.raw["errors"]["FAN"] = 1
    elif reason == "shutdown":
        hub.raw["system_state"] = "SYSTEM_OFF"
    elif reason == "cleared":
        hub.raw["tec"]["left"]["control_enabled"] = False
    elif reason == "water":
        hub.raw["water"]["reservoir"] = 0
    elif reason == "missing":
        hub.raw.pop("safetyOk")
    else:
        hub.raw["tec"]["left"]["setpoint"] = 19.5
    hub.auto_respond = True
    hub.push()
    with pytest.raises(HomeAssistantError):
        await asyncio.wait_for(request, 2)
    assert hub.commands == ["SET LEFT 24"]


@pytest.mark.parametrize("outcome", ["lost", "applied", "cleared", "other_side"])
async def test_cold_start_keeps_last_confirmed_step(hass, hub, bed, outcome):
    hub.raw["system_state"] = "SYSTEM_OFF"
    zone = hub.raw["tec"]["left"]
    zone["control_enabled"] = False
    hub.push()
    await hass.async_block_till_done()
    request = await pending(hub, bed.set_targets({"left": 25}))
    hub.command_received.clear()
    zone.update(control_enabled=True, setpoint=25)
    hub.push()
    await asyncio.wait_for(hub.command_received.wait(), 2)
    assert hub.commands == ["SET LEFT 25", "SYSTEM ON"]
    bed.offline()
    if outcome == "applied":
        hub.raw["system_state"] = "SYSTEM_ON"
    elif outcome == "cleared":
        zone["control_enabled"] = False
    elif outcome == "other_side":
        hub.raw["tec"]["right"]["control_enabled"] = True
    hub.auto_respond = True
    hub.push()
    if outcome == "cleared":
        await rejected(request, "state_changed")
    elif outcome == "other_side":
        await rejected(request, "other_side_enabled")
    else:
        await asyncio.wait_for(request, 2)
    assert hub.commands[2:] == (["SYSTEM ON"] if outcome == "lost" else [])


async def test_manual_shutdown_during_set_prevents_system_on(hass, hub, bed):
    hub.raw["system_state"] = "SYSTEM_OFF"
    hub.raw["tec"]["left"]["control_enabled"] = False
    hub.push()
    await hass.async_block_till_done()
    request = await pending(hub, bed.set_targets({"left": 25}))
    stop = asyncio.create_task(bed.clear())
    await asyncio.sleep(0)
    hub.auto_respond = True
    hub.raw["tec"]["left"].update(control_enabled=True, setpoint=25)
    hub.push()
    await rejected(request, "state_changed")
    await asyncio.wait_for(stop, 2)
    assert hub.commands == ["SET LEFT 25", "CLEAR BOTH"]


async def test_light_retries_only_missing_dimmer(hub, bed):
    request = await pending(hub, bed.set_light(25, (0, 10, 30)))
    bed.offline()
    hub.raw["led"].update(idle_r=0, idle_g=10, idle_b=30)
    hub.auto_respond = True
    hub.push()
    await asyncio.wait_for(request, 2)
    assert hub.commands == ["IB RGB 0 10 30", "IB DIMMER 25"]


async def test_no_replay_after_recovery_deadline(hass, hub, bed, freezer):
    request = await pending(hub, bed.set_targets({"left": 24}))
    bed.offline()
    freezer.tick(timedelta(seconds=RECONNECT_WINDOW))
    async_fire_time_changed_exact(hass)
    await rejected(request, "offline")
    hub.auto_respond = True
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["SET LEFT 24"]


async def test_cancelled_waiter_never_publishes_again(hass, hub, bed):
    request = await pending(hub, bed.clear("left"))
    bed.offline()
    await asyncio.sleep(0)
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request
    hub.auto_respond = True
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["CLEAR LEFT"]


async def test_publish_failure_waits_for_fresh_frames_and_is_bounded(hub, bed):
    attempts = asyncio.Queue()

    async def fail(command, *, qos):
        attempts.put_nowait((command, qos))
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="publish_failed"
        )

    with patch.object(bed.broker, "publish", fail):
        request = asyncio.create_task(bed.set_quiet(True))
        for attempt in range(3):
            if attempt:
                hub.push()
            assert await asyncio.wait_for(attempts.get(), 2) == (
                "FAN QUIET ON",
                0 if attempt else 1,
            )
            assert attempts.empty()
        await rejected(request, "publish_failed")
