"""Named temperature points before and after the per-side Daytime stop."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_curve_daytime import stream
from test_curve_runtime import BEDTIME, TOMORROW
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub
from test_occupancy_power import enable
from test_occupancy_power import report as report

pytestmark = pytest.mark.freeze_time(BEDTIME)


async def follow(curves, *, side="left", mode="steps", unit="°C", after_daytime=False):
    """An overnight schedule with optional targets after the Daytime shutoff."""
    points = [
        {"time": "22:00", "temperature": 22},
        {"time": "22:01", "temperature": 20, "name": "Settle in"},
        {"time": "22:02", "temperature": 21},
        {"time": "22:03", "temperature": 22},
        {"time": "22:04", "temperature": 23},
        {"time": "22:05", "temperature": 26, "name": "Sleep in"},
        {"time": "22:06", "temperature": 24},
    ]
    if after_daytime:
        points.extend(
            [
                {"time": "22:07", "temperature": 19, "name": "Afternoon"},
                {"time": "22:08", "temperature": 27, "name": "Evening"},
            ]
        )
    if unit == "°F":
        for point in points:
            point["temperature"] = round(32 + 1.8 * point["temperature"])
    await curves.save(side, {"unit": unit, "mode": mode, "points": points})
    await curves.control(side, "start")


@pytest.mark.freeze_time("2026-03-08T06:58:00Z")
@pytest.mark.parametrize("wake", ["01:59", "02:05"])
async def test_dst_gap_keeps_shutoff_and_last_named_target(
    hass, hub, curves, report, wake
):
    """A skipped hour can collapse Wake-up, Daytime and a later point onto 3 AM."""
    await hass.config.async_set_time_zone("America/New_York")
    await hass.async_block_till_done()
    points = [
        {"time": "22:00", "temperature": 22},
        {"time": "23:00", "temperature": 20},
        {"time": "01:00", "temperature": 22},
        {"time": wake, "temperature": 23},
        {"time": "02:15", "temperature": 24},
        {"time": "02:35", "temperature": 19, "name": "Later"},
    ]
    await curves.save("left", {"unit": "°C", "mode": "steps", "points": points})
    await curves.control("left", "start")
    await stream(report, 120)
    assert hub.commands == (["SET LEFT 23"] if wake == "01:59" else []) + ["CLEAR LEFT"]
    assert hub.state("climate", "left").state == "off"
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 19}
    assert curves.view("left").attributes["phase_name"] == "Later"
    assert curves.view("left").attributes["next_action"] == "on"


async def test_occupancy_shutoff_after_wake_skips_only_remaining_morning_points(
    hub, curves, report
):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await enable(hub, delay=5)
    await follow(curves, after_daytime=True)
    for _ in range(24):
        await report(0, 0, after=10)
    assert curves.view("left").phase == "wake_up"
    assert curves.view("left").attributes["daytime_pending"]
    await report(0, 5)
    await report(0, 5, after=5)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.state("climate", "right").state == "heat_cool"
    assert hub.state("climate", "left").attributes["temperature"] == 24
    assert curves.view("left").phase == "daytime"
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=7)


async def test_two_named_changes_and_confirmed_daytime(hub, curves, report):
    await follow(curves)
    await stream(report, 60)
    first = curves.view("left")
    assert first.phase == "custom"
    assert first.attributes["point_index"] == 1
    assert first.attributes["phase_name"] == "Settle in"
    assert not first.attributes["daytime_pending"]
    await stream(report, 180)
    wake = curves.view("left")
    assert wake.phase == "wake_up"
    assert wake.attributes["daytime_pending"] and wake.attributes["active"]
    assert wake.attributes["next_temperature"] == 26
    assert wake.attributes["next_action"] == "temperature"
    assert wake.next_at == BEDTIME + timedelta(minutes=5)
    await stream(report, 60)
    last = curves.view("left")
    assert last.phase == "custom"
    assert last.attributes["phase_name"] == "Sleep in"
    assert last.attributes["point_index"] == 5
    assert last.attributes["daytime_pending"] and not last.attributes["active"]
    assert last.attributes["next_temperature"] is None
    assert last.attributes["next_action"] == "off"
    await stream(report, 60)
    assert hub.commands == [
        "SET LEFT 20",
        "SET LEFT 21",
        "SET LEFT 22",
        "SET LEFT 23",
        "SET LEFT 26",
        "CLEAR LEFT",
    ]
    done = curves.view("left")
    assert done.phase == "daytime"
    assert done.attributes["point_index"] == 6
    assert done.attributes["phase_name"] is None
    assert done.attributes["next_action"] == "on"
    assert done.next_at == TOMORROW
    assert hub.state("climate", "left").attributes["temperature"] == 24
    await hub.call("climate", "left", "turn_on")
    assert hub.commands[-1] == "SET LEFT 24"


async def test_point_after_daytime_saves_until_a_manual_start_across_reload(
    hass, hub, curves, report
):
    await follow(curves, mode="gradual", after_daytime=True)
    await stream(report, 360)
    # No gradual steps into Daytime or out of it.
    assert hub.commands[-2:] == ["SET LEFT 26", "CLEAR LEFT"]
    done = curves.view("left")
    assert done.phase == "daytime" and done.attributes["point_index"] == 6
    assert done.next_at == BEDTIME + timedelta(minutes=7)
    assert done.attributes["next_action"] == "temperature"
    assert done.attributes["next_temperature"] == 19
    await stream(report, 59)
    assert hub.state("climate", "left").attributes["temperature"] == 24
    await stream(report, 1)
    left = hub.state("climate", "left")
    assert left.state == "off" and left.attributes["temperature"] == 19
    assert left.attributes["target_status"] == "saved"
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 19}
    assert hub.raw["tec"]["left"] == {"control_enabled": False, "setpoint": 26}

    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert restored.phase == "custom"
    assert restored.attributes["phase_name"] == "Afternoon"
    assert restored.attributes["point_index"] == 7
    assert not restored.attributes["daytime_pending"]
    assert restored.next_at == BEDTIME + timedelta(minutes=8)
    assert restored.attributes["next_action"] == "temperature"
    assert restored.attributes["next_temperature"] == 27
    assert hub.state("climate", "left").attributes["temperature"] == 19
    assert hub.commands[-1] == "CLEAR LEFT"
    await hub.call("climate", "left", "turn_on")
    assert hub.commands[-2:] == ["CLEAR LEFT", "SET LEFT 19"]
    assert "next_start_temperatures_c" not in hub.entry.options


async def test_point_after_daytime_waits_for_a_running_side_to_confirm(
    hass, hub, curves, report, freezer
):
    await follow(curves, mode="gradual", after_daytime=True)
    await stream(report, 360)
    await hub.call("climate", "left", "turn_on")
    await stream(report, 59)
    assert hub.commands[-2:] == ["CLEAR LEFT", "SET LEFT 24"]
    hub.auto_respond = False
    hub.command_received.clear()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.wait_for(hub.command_received.wait(), 1)
    assert hub.commands[-1] == "SET LEFT 19"
    pending = hub.state("climate", "left").attributes
    assert pending["temperature"] == 24 and pending["target_status"] == "pending"
    assert pending["pending_temperature_c"] == 19

    hub.raw["tec"]["left"]["setpoint"] = 19
    hub.auto_respond = True
    await report(5, 0, after=0)
    confirmed = hub.state("climate", "left").attributes
    assert confirmed["temperature"] == 19 and confirmed["target_status"] == "reported"
    assert "pending_temperature_c" not in confirmed
    await stream(report, 60)
    assert hub.commands[-3:] == ["SET LEFT 24", "SET LEFT 19", "SET LEFT 27"]
    assert hub.state("climate", "left").state == "heat_cool"
    assert hub.state("climate", "left").attributes["temperature"] == 27
    evening = curves.view("left")
    assert evening.phase == "custom" and evening.attributes["point_index"] == 8
    assert evening.attributes["phase_name"] == "Evening"
    assert evening.attributes["next_action"] == "on"
    assert evening.next_at == TOMORROW


async def test_early_stop_skips_sleep_in_but_keeps_points_after_daytime(
    hub, curves, report
):
    await follow(curves, after_daytime=True)
    await stream(report, 250)
    await report()  # Empty before the 22:05 Sleep in point.
    assert hub.commands[-2:] == ["SET LEFT 23", "CLEAR LEFT"]
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=7)
    hub.raw["system_state"] = "SYSTEM_OFF"
    await stream(report, 169, right=5)
    assert hub.state("climate", "left").attributes["temperature"] == 19
    await stream(report, 60, right=5)
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 27}
    assert hub.state("climate", "left").state == "off"
    assert hub.raw["system_state"] == "SYSTEM_OFF"
    assert hub.commands[-2:] == ["SET LEFT 23", "CLEAR LEFT"]
    assert curves.view("left").next_at == TOMORROW


@pytest.mark.parametrize("disabled", [False, True])
async def test_night_shutdown_or_disabled_schedule_suppresses_later_points(
    hub, curves, report, disabled
):
    await follow(curves, after_daytime=True)
    if disabled:
        await stream(report, 360)
        await curves.control("left", "stop")
    else:
        await hub.call("climate", "left", "turn_off")
    await stream(report, 120 if disabled else 480)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["temperature"] == (
        24 if disabled else 22
    )
    assert curves.view("left").next_at == (None if disabled else TOMORROW)


@pytest.mark.parametrize("mode", ["steps", "gradual"])
async def test_early_stop_retires_the_remaining_morning(hub, curves, report, mode):
    await follow(curves, mode=mode)
    await stream(report, 250)
    await report()
    assert hub.commands[-1] == "CLEAR LEFT"
    assert curves.view("left").next_at == TOMORROW
    await hub.call("climate", "left", "turn_on")
    await stream(report, 120)
    assert hub.commands[-2:] == ["CLEAR LEFT", "SET LEFT 24"]
    assert curves.view("left").next_at == TOMORROW


@pytest.mark.parametrize("when", [241, 301], ids=["before-sleep-in", "after-sleep-in"])
async def test_morning_adjustment_holds_until_sleep_in_or_daytime(
    hub, curves, report, when
):
    await follow(curves, mode="gradual")
    await stream(report, when)
    await hub.call("climate", "left", "set_temperature", temperature=19)
    held = curves.view("left")
    assert held.attributes["status"] == "hold"
    assert held.attributes["daytime_pending"]
    before_sleep_in = when < 300
    assert held.attributes["next_action"] == (
        "temperature" if before_sleep_in else "off"
    )
    assert held.attributes["next_temperature"] == (26 if before_sleep_in else None)
    due = 300 if before_sleep_in else 360
    assert held.next_at == BEDTIME + timedelta(seconds=due)
    await stream(report, due - when - 1)
    # No intermediate ramp steps while held.
    assert hub.commands[-1] == "SET LEFT 19"
    await report(5, 0)
    if before_sleep_in:
        assert hub.commands[-1] == "SET LEFT 26"
        current = curves.view("left")
        assert current.attributes["phase_name"] == "Sleep in"
        assert current.attributes["status"] != "hold"
        assert current.attributes["next_action"] == "off"
        await stream(report, 60)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert curves.view("left").next_at == TOMORROW
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 24}


async def test_enabling_after_wake_skips_extra_points_and_shutoff(hub, curves, advance):
    await advance(250)
    await follow(curves)
    assert curves.view("left").next_at == TOMORROW
    await advance(120)
    assert not hub.commands


async def test_gradual_morning_and_reload_after_custom_point(hass, hub, curves, report):
    await follow(curves, mode="gradual")
    await stream(report, 240)
    await stream(report, 60)
    assert hub.commands[-4:] == [
        "SET LEFT 23",
        "SET LEFT 24",
        "SET LEFT 25",
        "SET LEFT 26",
    ]
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert restored.attributes["phase_name"] == "Sleep in"
    assert restored.attributes["next_action"] == "off"
    await stream(report, 60)
    assert hub.commands[-1] == "CLEAR LEFT"


@pytest.mark.parametrize("source", ["hold", "external"])
@pytest.mark.parametrize("empty", [False, True])
async def test_hold_after_wake_preserves_the_daytime_stop_across_reload(
    hass, hub, curves, report, empty, source
):
    await follow(curves, mode="gradual")
    await stream(report, 245)
    if source == "hold":
        await curves.control("left", "hold")
    else:
        hub.raw["tec"]["left"]["setpoint"] = 19
        await report(5, 0, after=0)
    await stream(report, 30)
    assert hub.commands[-1] == "SET LEFT 23"
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert restored.attributes["daytime_pending"]
    assert restored.attributes["status"] == "hold"
    assert restored.next_at == BEDTIME + timedelta(minutes=5)
    await stream(report, 90, right=5 if empty else 0)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert ("SET LEFT 26" in hub.commands) is not empty


async def test_simultaneous_daytime_only_clears_scheduled_sides(
    hub, curves, report, mqtt_mock
):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await report(0, 0, after=0)
    await follow(curves)
    await follow(curves, side="right", unit="°F")
    await stream(report, 250)
    await report()
    assert sorted(hub.commands[-2:]) == ["CLEAR LEFT", "CLEAR RIGHT"]
    assert all(
        c.args[2:] == (0, False) for c in mqtt_mock.async_publish.call_args_list[-2:]
    )
    assert hub.entry.options["next_start_temperatures_c"] == {
        "left": 24,
        "right": 23.89,
    }
    assert hub.state("climate", "right").state == "off"
    assert curves.view("right").next_at == TOMORROW


async def test_unconfirmed_stop_does_not_claim_a_new_temperature(hub, curves, report):
    await follow(curves)
    await stream(report, 250)
    hub.auto_respond = False
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0):
        await report()
    assert hub.commands[-1] == "CLEAR LEFT"
    assert curves.view("left").attributes["status"] == "paused"
    assert hub.state("climate", "left").state == "heat_cool"
    assert hub.state("climate", "left").attributes["temperature"] == 23
    assert "next_start_temperatures_c" not in hub.entry.options


@pytest.mark.parametrize("applied", [False, True])
async def test_daytime_interrupted_after_publish(
    hass, hub, curves, report, freezer, applied
):
    await follow(curves)
    await stream(report, 359)
    hub.auto_respond = False
    hub.command_received.clear()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.wait_for(hub.command_received.wait(), 1)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert "next_start_temperatures_c" not in hub.entry.options
    hub.entry.runtime_data.offline()
    await asyncio.sleep(0)
    hub.auto_respond = True
    if applied:
        hub.raw["tec"]["left"]["control_enabled"] = False
    await report(5, 0, after=10)
    assert hub.commands.count("CLEAR LEFT") == (1 if applied else 2)
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 24}
    assert curves.view("left").next_at == TOMORROW


async def test_next_bedtime_starts_with_its_own_target_after_daytime_and_reload(
    hass, hub, curves, report, freezer
):
    """A saved Daytime value must never replace the next night's scheduled start."""
    await follow(curves)
    await stream(report, 360)
    assert hub.commands[-1] == "CLEAR LEFT"
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 24}
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    freezer.move_to(TOMORROW - timedelta(seconds=11))
    hub.raw["system_state"] = "SYSTEM_OFF"
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await report(5, 5)
    restored = hub.entry.runtime_data.curves
    assert restored.view("left").next_at == TOMORROW
    assert hub.state("climate", "left").attributes["temperature"] == 24
    await report(after=10)
    assert hub.commands[-2:] == ["SET LEFT 22", "SYSTEM ON"]
    assert "next_start_temperatures_c" not in hub.entry.options
    hub.raw["system_state"] = "SYSTEM_ON"
    await report()
    await stream(report, 60)
    assert restored.view("left").attributes["phase_name"] == "Settle in"
    assert hub.commands[-1] == "SET LEFT 20"


async def test_disabling_while_reconnecting_cancels_a_pending_daytime(
    hass, hub, curves, report
):
    await follow(curves)
    await stream(report, 255)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    restored = hub.entry.runtime_data.curves
    await restored.control("left", "stop")
    saved = hub.entry.options["temperature_curves"]["left"]
    assert "daytime_until" not in saved
    assert "skip_until" not in saved
    assert saved["enabled"] is False
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report()
    await report()
    view = hub.entry.runtime_data.curves.view("left")
    assert view.attributes["status"] == "off"
    assert view.next_at is None
    assert "CLEAR LEFT" not in hub.commands


async def test_manual_change_while_restarting_a_morning_hold_cancels_shutoff(
    hass, hub, curves, report
):
    await follow(curves, mode="gradual")
    await stream(report, 245)
    await curves.control("left", "hold")
    await stream(report, 30)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    # Even a manual target that matches today's ramp is different from the hold.
    hub.raw["tec"]["left"]["setpoint"] = 24
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert not restored.attributes["daytime_pending"]
    assert restored.next_at == TOMORROW
    await stream(report, 100, right=5)
    assert "CLEAR LEFT" not in hub.commands


@pytest.mark.parametrize("manual", [False, True])
async def test_morning_point_missed_during_restart_is_not_a_manual_change(
    hass, hub, curves, report, freezer, manual
):
    await follow(curves)
    await stream(report, 250)
    assert hub.commands[-1] == "SET LEFT 23"
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    freezer.tick(timedelta(seconds=60))  # Miss the 26 °C Snooze point.
    if manual:
        # A user could choose even the same target as the missed step.
        hub.raw["tec"]["left"]["setpoint"] = 26
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert restored.attributes["daytime_pending"] is not manual
    assert hub.commands[-1] == "SET LEFT 23"
    await stream(report, 50)
    assert "SET LEFT 26" not in hub.commands
    assert hub.commands.count("CLEAR LEFT") == (0 if manual else 1)
