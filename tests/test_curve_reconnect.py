"""Interrupt scheduled writes after MQTT publish but before a live confirmation."""

import asyncio
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_bedtime import arm
from test_curve_bedtime import idle as idle
from test_curve_runtime import BEDTIME, FAST_RAMP, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub

pytestmark = pytest.mark.freeze_time(BEDTIME)


@pytest.fixture
def interrupt(hass, hub, advance, freezer):
    """Let the scheduled SET reach the simulated hub, then lose its report."""

    async def at(seconds, command, *, disconnect=True):
        await advance(seconds - 1)
        hub.auto_respond = False
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed_exact(hass)
        await asyncio.wait_for(hub.command_received.wait(), 1)
        assert hub.commands == [command]
        if disconnect:
            hub.entry.runtime_data.offline()
        await asyncio.sleep(0)
        hub.auto_respond = True

    return at


@pytest.mark.parametrize("disconnect", [False, True], ids=["silence", "offline"])
@pytest.mark.parametrize("applied", [False, True])
async def test_interrupted_bedtime_finishes_only_missing_steps(
    hass, hub, idle, interrupt, freezer, applied, disconnect
):
    await arm(idle)
    await interrupt(60, "SET LEFT 19", disconnect=disconnect)
    freezer.tick(timedelta(seconds=10))
    if applied:
        hub.raw["tec"]["left"].update(control_enabled=True, setpoint=19)
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["SET LEFT 19"] * (1 if applied else 2) + ["SYSTEM ON"]
    assert idle.view("left").attributes["status"] == "starting"


@pytest.mark.parametrize("reason", ["expired", "stop", "skip", "manual_off"])
async def test_interrupted_bedtime_must_still_be_authorized(
    hass, hub, idle, interrupt, freezer, reason
):
    await arm(idle)
    await interrupt(60, "SET LEFT 19")
    freezer.tick(timedelta(seconds=61 if reason == "expired" else 10))
    async_fire_time_changed_exact(hass)
    if reason in ("stop", "skip"):
        await idle.control("left", reason)
    off = None
    if reason == "manual_off":
        off = asyncio.create_task(hub.entry.runtime_data.clear("left"))
        await asyncio.sleep(0)
    # The first report confirms SET, but it is too late to start shared power.
    hub.raw["tec"]["left"].update(control_enabled=True, setpoint=19)
    hub.push()
    if off is not None:
        await off
    await hass.async_block_till_done()
    expected = ["SET LEFT 19"]
    if reason == "manual_off":
        expected.append("CLEAR LEFT")
    assert hub.commands == expected
    assert hub.raw["system_state"] == "SYSTEM_OFF"


@pytest.mark.parametrize("applied", [False, True])
async def test_interrupted_gradual_step_yields_to_current_target(
    hass, hub, curves, interrupt, freezer, advance, applied
):
    await start(curves, points=FAST_RAMP)
    await interrupt(15, "SET LEFT 21")
    freezer.tick(timedelta(seconds=20))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    if applied:
        hub.raw["tec"]["left"]["setpoint"] = 21
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["SET LEFT 21", "SET LEFT 20"]
    await advance(10)
    assert hub.commands == ["SET LEFT 21", "SET LEFT 20", "SET LEFT 19"]


@pytest.mark.parametrize("applied", [False, True])
async def test_delayed_bedtime_starts_at_current_gradual_target(
    hass, hub, idle, interrupt, freezer, applied
):
    await start(idle, points=((1, 19), (2, 21), (3, 22), (-1, 23), (0, 22)))
    await interrupt(60, "SET LEFT 19")
    freezer.tick(timedelta(seconds=31))
    if applied:
        hub.raw["tec"]["left"].update(control_enabled=True, setpoint=19)
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["SET LEFT 19", "SET LEFT 20", "SYSTEM ON"]
    assert idle.view("left").attributes["status"] == "starting"


async def test_gap_across_wake_delivers_wake_not_the_missed_step(
    hass, hub, curves, advance, freezer
):
    await start(curves, points=((0, 22), (1, 20), (2, 21), (3, 23), (4, 25)))
    await advance(135)
    assert hub.commands[-1] == "SET LEFT 21"
    freezer.tick(timedelta(seconds=49))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands[-2:] == ["SET LEFT 21", "SET LEFT 23"]
    assert curves.view("left").attributes["daytime_pending"]
