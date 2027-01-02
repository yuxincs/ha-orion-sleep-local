"""Temperature overrides during the whole day against the in-memory MQTT hub."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_bedtime import arm
from test_curve_bedtime import idle as idle
from test_curve_custom import follow
from test_curve_daytime import stream
from test_curve_runtime import BEDTIME, TOMORROW, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub
from test_occupancy_power import enable
from test_occupancy_power import report as report

pytestmark = pytest.mark.freeze_time(BEDTIME)


@pytest.mark.parametrize("powered", [False, True])
async def test_daytime_and_afternoon_resume_do_not_change_power(
    hub, curves, report, powered
):
    await follow(curves, after_daytime=True)
    await stream(report, 360)
    if powered:
        await hub.call("climate", "left", "turn_on")
    original = len(hub.commands)
    assert curves.view("left").attributes["status"] != "hold"
    await hub.call("climate", "left", "set_temperature", temperature=25)
    held = curves.view("left")
    assert held.attributes["status"] == "hold"
    assert held.phase == "daytime"
    assert held.attributes["planned_temperature"] == 24
    assert held.attributes["next_action"] == "temperature"
    assert held.attributes["next_temperature"] == 19
    assert not held.attributes["active"]  # Follow occupancy is still allowed.
    assert held.next_at == BEDTIME + timedelta(minutes=7)
    await curves.control("left", "resume")
    assert hub.state("climate", "left").attributes["temperature"] == 24
    assert curves.view("left").attributes["status"] != "hold"
    assert hub.commands[original:] == (
        ["SET LEFT 25", "SET LEFT 24"] if powered else []
    )

    await hub.call("climate", "left", "set_temperature", temperature=25)
    await stream(report, 59)
    assert hub.state("climate", "left").attributes["temperature"] == 25
    await report(5, 0)
    assert hub.state("climate", "left").attributes["temperature"] == 19
    assert curves.view("left").attributes["status"] != "hold"
    await hub.call("climate", "left", "set_temperature", temperature=20)
    custom = curves.view("left")
    assert custom.phase == "custom" and custom.attributes["phase_name"] == "Afternoon"
    assert custom.next_at == BEDTIME + timedelta(minutes=8)
    assert custom.attributes["planned_temperature"] == 19
    await curves.control("left", "resume")
    assert hub.state("climate", "left").attributes["temperature"] == 19
    await stream(report, 60)
    assert hub.state("climate", "left").attributes["temperature"] == 27
    assert hub.state("climate", "left").state == ("heat_cool" if powered else "off")
    assert hub.commands[original:] == (
        [
            "SET LEFT 25",
            "SET LEFT 24",
            "SET LEFT 25",
            "SET LEFT 19",
            "SET LEFT 20",
            "SET LEFT 19",
            "SET LEFT 27",
        ]
        if powered
        else []
    )


@pytest.mark.parametrize("resume", [False, True])
async def test_off_hold_after_early_departure_survives_reload_and_skips_snooze(
    hass, hub, curves, report, resume
):
    await follow(curves, after_daytime=True)
    await stream(report, 245)
    await report()
    assert hub.commands[-1] == "CLEAR LEFT"
    await hub.call("climate", "left", "set_temperature", temperature=28)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report()
    restored = hub.entry.runtime_data.curves
    held = restored.view("left")
    assert held.attributes["status"] == "hold"
    assert held.phase == "daytime" and held.attributes["planned_temperature"] == 24
    assert not held.attributes["daytime_pending"]
    assert held.next_at == BEDTIME + timedelta(minutes=7)
    if resume:
        await restored.control("left", "resume")
    await stream(report, 172, right=5)
    assert hub.state("climate", "left").attributes["temperature"] == (
        24 if resume else 28
    )
    await report()
    assert hub.state("climate", "left").attributes["temperature"] == 19
    assert restored.view("left").attributes["status"] == "scheduled"
    assert hub.commands[-1] == "CLEAR LEFT" and hub.commands.count("CLEAR LEFT") == 1
    assert hub.state("climate", "left").state == "off"


async def test_edit_an_afternoon_point_retimes_hold_without_setting_target(
    hub, curves, report
):
    await follow(curves, after_daytime=True)
    await stream(report, 360)
    await hub.call("climate", "left", "turn_on")
    hub.raw["tec"]["left"]["setpoint"] = 29
    await report(5, 0, after=0)
    held = curves.view("left")
    assert (
        held.attributes["status"] == "hold"
        and held.attributes["next_temperature"] == 19
    )
    profile = held.attributes["curve"]
    profile["points"][-2]["time"] = "22:09"
    await curves.save("left", profile)
    updated = curves.view("left")
    assert updated.attributes["status"] == "hold"
    assert updated.next_at == BEDTIME + timedelta(minutes=8)
    assert updated.attributes["next_temperature"] == 27
    await stream(report, 119)
    assert hub.state("climate", "left").attributes["temperature"] == 29
    assert hub.commands[-1] == "SET LEFT 24"
    await report(5, 0)
    assert hub.commands[-1] == "SET LEFT 27"
    assert curves.view("left").attributes["status"] != "hold"


async def test_off_hold_lasts_to_bedtime_and_bedtime_starts_once(hub, idle, advance):
    await arm(idle)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    held = idle.view("left")
    assert held.attributes["status"] == "hold" and held.phase == "daytime"
    assert held.attributes["next_action"] == "on"
    assert held.attributes["next_temperature"] == 19
    assert held.next_at == BEDTIME + timedelta(minutes=1)
    await advance(59)
    assert not hub.commands
    await advance(1)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]
    assert idle.view("left").attributes["status"] == "starting"
    hub.raw["system_state"] = "SYSTEM_ON"
    await advance(1)
    assert idle.view("left").attributes["status"] == "following"
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]


@pytest.mark.parametrize("resume", [False, True])
async def test_overnight_off_edit_saves_only_and_never_powers_on(
    hub, idle, advance, resume
):
    await start(idle)
    await hub.call("climate", "left", "set_temperature", temperature=27)
    held = idle.view("left")
    assert held.attributes["status"] == "hold" and not held.attributes["active"]
    assert held.next_at == BEDTIME + timedelta(minutes=1)
    if resume:
        await idle.control("left", "resume")
    await advance(59)
    expected = 22 if resume else 27
    assert hub.state("climate", "left").attributes["temperature"] == expected
    await advance(1)
    assert hub.state("climate", "left").attributes["temperature"] == (
        22 if resume else 20
    )
    assert idle.view("left").next_at == TOMORROW
    assert hub.state("climate", "left").state == "off" and not hub.commands


async def test_unconfirmed_live_change_leaves_daytime_armed_without_a_hold(
    hub, curves, report
):
    await follow(curves)
    await stream(report, 310)
    hub.auto_respond = False
    with (
        patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0),
        pytest.raises(HomeAssistantError) as error,
    ):
        await hub.call("climate", "left", "set_temperature", temperature=29)
    assert error.value.translation_key == "unconfirmed"
    assert curves.view("left").attributes["status"] == "waiting"
    assert curves.view("left").attributes["daytime_pending"]
    assert hub.state("climate", "left").attributes["temperature"] == 26
    hub.auto_respond = True
    await stream(report, 50)
    assert hub.commands[-1] == "CLEAR LEFT"


@pytest.mark.parametrize("morning", [False, True])
async def test_daylight_hold_cannot_lose_bedtime_during_prolonged_gap(
    hass, hub, curves, report, freezer, morning
):
    await follow(curves)
    await stream(report, 250 if morning else 360)
    await hub.call("climate", "left", "set_temperature", temperature=28)
    assert curves.view("left").attributes["status"] == "hold"
    before = list(hub.commands)
    freezer.tick(timedelta(seconds=70))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    await report(5, 0)
    view = curves.view("left")
    assert not view.attributes["daytime_pending"]
    assert view.attributes["next_action"] == "on"
    assert view.next_at == TOMORROW
    assert hub.commands == before


async def test_powered_off_during_reload_cannot_restore_conditional_stop(
    hass, hub, curves, report
):
    await follow(curves)
    await stream(report, 250)
    await hub.call("climate", "left", "set_temperature", temperature=27)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    hub.raw["tec"]["left"]["control_enabled"] = False
    await report(5, 0)
    view = hub.entry.runtime_data.curves.view("left")
    assert not view.attributes["daytime_pending"]
    assert view.attributes["status"] == "scheduled"
    assert view.next_at == TOMORROW
    await stream(report, 110)
    assert hub.commands[-1] == "SET LEFT 27"


async def test_daytime_hold_does_not_block_follow_occupancy(hub, curves, report):
    await follow(curves, after_daytime=True)
    await stream(report, 360)
    await enable(hub)
    await report()
    await report()
    await hub.call("climate", "left", "set_temperature", temperature=27)
    await report(5, 0)
    await report(5, 0, after=3)
    assert hub.commands[-1] == "SET LEFT 27"
    assert curves.view("left").attributes["status"] == "hold"
    await stream(report, 54)
    assert hub.commands[-1] == "SET LEFT 19"
    assert curves.view("left").attributes["status"] != "hold"
