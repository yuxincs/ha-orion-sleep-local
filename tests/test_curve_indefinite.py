"""Hold a temperature through schedule changes without overriding bed power."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_curve_bedtime import arm
from test_curve_bedtime import idle as idle
from test_curve_custom import follow
from test_curve_daytime import stream
from test_curve_runtime import BEDTIME, TOMORROW, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub
from test_occupancy_power import arrive, enable
from test_occupancy_power import report as report

pytestmark = pytest.mark.freeze_time(BEDTIME)


def _held(curves):
    view = curves.view("left")
    assert view.attributes["status"] == "hold"
    assert view.attributes["hold_until_cancelled"] is True
    return view


@pytest.mark.parametrize("trigger", ["empty", "deadline"])
async def test_held_temperature_survives_daytime_and_starts_next_night(
    hass, hub, curves, report, freezer, trigger
):
    await follow(curves, mode="gradual", after_daytime=True)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await curves.control("left", "hold", until_cancelled=True)
    await hub.call("climate", "left", "set_temperature", temperature=28)
    await stream(report, 245)
    morning = _held(curves)
    assert morning.attributes["daytime_pending"]
    assert morning.next_at == BEDTIME + timedelta(minutes=6)
    assert hub.commands == ["SET LEFT 25", "SET LEFT 28"]
    if trigger == "empty":
        await report()
    else:
        await stream(report, 115)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 28}
    await stream(report, 240)  # Pass both afternoon points.
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["temperature"] == 28
    assert _held(curves).next_at == TOMORROW
    assert hub.commands == ["SET LEFT 25", "SET LEFT 28", "CLEAR LEFT"]

    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    freezer.move_to(TOMORROW - timedelta(seconds=11))
    hub.raw["system_state"] = "SYSTEM_OFF"
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves
    assert _held(restored).next_at == TOMORROW
    await report(5, 0, after=10)
    hub.raw["system_state"] = "SYSTEM_ON"
    await report(5, 0)
    await stream(report, 60)  # The next night's first named change is held too.
    assert hub.commands[3:] == ["SET LEFT 28", "SYSTEM ON"]
    _held(restored)


@pytest.mark.parametrize("other_timed", [False, True])
async def test_joint_bedtime_combines_held_and_scheduled_targets(
    hub, idle, advance, other_timed
):
    await arm(idle)
    await arm(idle, "right", 23)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await idle.control("left", "hold", until_cancelled=True)
    await hub.call("climate", "left", "set_temperature", temperature=26)
    if other_timed:
        await hub.call("climate", "right", "set_temperature", temperature=29)
    assert not hub.commands
    await advance(60)
    assert hub.commands == ["SET BOTH 26 23", "SYSTEM ON"]
    hub.raw["system_state"] = "SYSTEM_ON"
    await advance(60)
    _held(idle)
    assert idle.view("right").attributes["status"] == "following"
    assert hub.commands == ["SET BOTH 26 23", "SYSTEM ON", "SET RIGHT 20"]


async def test_external_adjustment_survives_edit_and_reload_until_resume(
    hass, hub, curves, report
):
    await follow(curves)
    await curves.control("left", "hold", until_cancelled=True)
    hub.raw["tec"]["left"]["setpoint"] = 29
    await report(5, 0)
    profile = _held(curves).attributes["curve"]
    profile["points"][1]["temperature"] = 18
    await curves.save("left", profile)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await stream(report, 60)
    restored = hub.entry.runtime_data.curves
    _held(restored)
    assert not hub.commands
    assert hub.state("climate", "left").attributes["temperature"] == 29
    await restored.control("left", "resume")
    assert hub.commands == ["SET LEFT 18"]
    assert restored.view("left").attributes["status"] == "following"
    assert not restored.view("left").attributes["hold_until_cancelled"]


async def test_switch_to_timed_hold_uses_the_current_period(hub, curves, advance):
    await start(curves)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await curves.control("left", "hold", until_cancelled=True)
    await advance(65)
    _held(curves)
    await curves.control("left", "hold", until_cancelled=False)
    timed = curves.view("left")
    assert timed.attributes["status"] == "hold"
    assert not timed.attributes["hold_until_cancelled"]
    assert timed.next_at == BEDTIME + timedelta(minutes=2)
    await advance(54)
    assert hub.commands == ["SET LEFT 25"]
    await advance(1)
    assert hub.commands == ["SET LEFT 25", "SET LEFT 21"]
    assert curves.view("left").attributes["status"] == "following"


async def test_resume_after_early_shutoff_saves_daytime_and_skips_sleep_in(
    hub, curves, report
):
    await follow(curves, after_daytime=True)
    await curves.control("left", "hold", until_cancelled=True)
    await stream(report, 245)
    await report()
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 22}
    await curves.control("left", "resume")
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 24}
    await stream(report, 173, right=5)
    assert hub.state("climate", "left").attributes["temperature"] == 24
    await report()
    assert hub.state("climate", "left").attributes["temperature"] == 19
    assert hub.state("climate", "left").state == "off"
    assert hub.commands == ["CLEAR LEFT"]


async def test_manual_shutoff_preserves_hold_and_updated_target_through_reload(
    hass, hub, curves, advance
):
    await start(curves)
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await curves.control("left", "hold", until_cancelled=True)
    await hub.call("climate", "left", "turn_off")
    assert _held(curves).next_at == TOMORROW
    assert not _held(curves).attributes["active"]
    await hub.call("climate", "left", "set_temperature", temperature=27)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await advance(1)
    restored = hub.entry.runtime_data.curves
    assert _held(restored).next_at == TOMORROW
    assert hub.state("climate", "left").attributes["temperature"] == 27
    await restored.control("left", "hold", until_cancelled=False)
    assert restored.view("left").attributes["status"] == "hold"
    assert not restored.view("left").attributes["hold_until_cancelled"]
    assert restored.view("left").next_at == TOMORROW
    await restored.control("left", "hold", until_cancelled=True)
    await advance(60)
    assert _held(restored).next_at == TOMORROW
    assert hub.commands == ["SET LEFT 25", "CLEAR LEFT"]
    await restored.control("left", "resume")
    assert hub.state("climate", "left").attributes["temperature"] == 20
    assert hub.state("climate", "left").state == "off"
    assert hub.commands == ["SET LEFT 25", "CLEAR LEFT"]


async def test_disabling_schedule_clears_indefinite_hold(hass, hub, curves, advance):
    await start(curves)
    await curves.control("left", "hold", until_cancelled=True)
    await curves.control("left", "stop")
    assert not curves.view("left").attributes["hold_until_cancelled"]
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await advance(60)
    assert not hub.commands
    restored = hub.entry.runtime_data.curves
    await restored.control("left", "start")
    assert restored.view("left").attributes["status"] == "following"
    assert hub.commands == ["SET LEFT 20"]


async def test_indefinite_hold_during_wake_survives_a_restart(
    hass, hub, curves, report
):
    await follow(curves, after_daytime=True)
    await stream(report, 250)
    await hub.call("climate", "left", "set_temperature", temperature=28)
    await curves.control("left", "hold", until_cancelled=True)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves
    assert _held(restored).attributes["daytime_pending"]
    assert _held(restored).attributes["next_action"] == "off"
    await stream(report, 109)
    assert hub.commands[-2:] == ["SET LEFT 28", "CLEAR LEFT"]
    assert _held(restored).next_at == TOMORROW
    assert hub.state("climate", "left").attributes["temperature"] == 28


async def test_occupancy_start_reuses_the_latest_off_side_indefinite_target(
    hub, curves, report
):
    await follow(curves, after_daytime=True)
    await hub.call("climate", "left", "set_temperature", temperature=27)
    await curves.control("left", "hold", until_cancelled=True)
    await stream(report, 360)
    assert not _held(curves).attributes["active"]
    assert hub.commands == ["SET LEFT 27", "CLEAR LEFT"]
    await enable(hub)
    await report()
    await report()
    await hub.call("climate", "left", "set_temperature", temperature=29)
    await arrive(report)
    assert hub.commands == ["SET LEFT 27", "CLEAR LEFT", "SET BOTH 29 24"]
    await stream(report, 120)
    assert hub.commands[-1] == "SET BOTH 29 24"
    assert _held(curves).next_at == TOMORROW
    await curves.control("left", "resume")
    assert hub.commands[-1] == "SET LEFT 27"


async def test_unconfirmed_daytime_stop_cannot_save_a_held_target(hub, curves, report):
    await follow(curves)
    await curves.control("left", "hold", until_cancelled=True)
    await stream(report, 245)
    hub.auto_respond = False
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0):
        await report()
    assert hub.commands == ["CLEAR LEFT"]
    assert curves.view("left").attributes["status"] == "paused"
    assert "next_start_temperatures_c" not in hub.entry.options
