"""Daytime shuts off the scheduled side when the bed clears or time runs out."""

import asyncio
from copy import deepcopy
from datetime import timedelta

import pytest
from homeassistant.exceptions import ServiceValidationError
from test_curve_runtime import BEDTIME, TOMORROW, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub
from test_homeassistant import sensor
from test_occupancy_power import arrive, enable
from test_occupancy_power import report as report

pytestmark = pytest.mark.freeze_time(BEDTIME)

POINTS = ((0, 22), (1, 20), (2, 21), (3, 23), (4, 26))
DAYTIME = "CLEAR LEFT"


async def stream(report, seconds, *, right=0):
    """Keep both sensors fresh with the left pad clear and the right occupied."""
    while seconds:
        step = min(10, seconds)
        await report(5, right, after=step)
        seconds -= step


async def test_last_departure_applies_daytime_once_without_follow_occupancy(
    hub, curves, report
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    # An empty left pad alone must not end its wake-up temperature.
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21", "SET LEFT 23"]
    wake = curves.view("left")
    assert wake.phase == "wake_up" and wake.attributes["daytime_pending"]
    assert not wake.attributes["active"]
    assert wake.next_at == BEDTIME + timedelta(minutes=4)
    assert wake.attributes["next_temperature"] is None
    assert wake.attributes["next_action"] == "off"
    await report()
    assert hub.commands[-1] == DAYTIME
    assert hub.state("sensor", "left_curve_phase").state == "daytime"
    assert not curves.view("left").attributes["daytime_pending"]
    assert curves.view("left").next_at == TOMORROW
    assert hub.state("climate", "left").attributes["temperature"] == 26
    await stream(report, 50)
    await report()
    assert hub.commands[3:] == [DAYTIME]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["target_status"] == "saved"
    assert hub.raw["tec"]["left"]["setpoint"] == 23
    assert curves.view("left").attributes["next_action"] == "on"


@pytest.mark.parametrize("trigger", ["empty", "deadline"])
async def test_pending_daytime_survives_reload_once(hass, hub, curves, report, trigger):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    deadline = BEDTIME + timedelta(minutes=4)
    assert (
        hub.entry.options["temperature_curves"]["left"]["daytime_until"]
        == deadline.isoformat()
    )
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    restored = hub.entry.runtime_data.curves
    assert restored.view("left").next_at is None
    # Neither a retained packet nor a single new sample confirms an empty bed.
    hub.push(retain=True)
    await hass.async_block_till_done()
    assert restored.view("left").next_at is None
    await report(5, 5 if trigger == "empty" else 0)
    assert restored.view("left").next_at == deadline
    assert restored.view("left").attributes["daytime_pending"]
    assert hub.commands[-1] == "SET LEFT 23"
    if trigger == "empty":
        await report()
    else:
        await stream(report, 49)
    assert hub.commands[3:] == [DAYTIME]
    assert "daytime_until" not in hub.entry.options["temperature_curves"]["left"]
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    await report()
    await report()
    done = hub.entry.runtime_data.curves.view("left")
    assert done.phase == "daytime" and done.next_at == TOMORROW
    assert done.attributes["point_index"] == 4
    assert hub.state("climate", "left").attributes["temperature"] == 26
    await stream(report, 60, right=5)
    assert hub.commands[3:] == [DAYTIME]


@pytest.mark.parametrize(
    "reason", ["expired", "late_report", "off", "manual", "missed_wake"]
)
async def test_restart_never_replays_daytime(
    hass, hub, curves, report, freezer, reason
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 170 if reason == "missed_wake" else 190)
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    if reason == "expired":
        freezer.tick(timedelta(seconds=51))
    elif reason == "off":
        hub.raw["tec"]["left"]["control_enabled"] = False
    elif reason == "manual":
        hub.raw["tec"]["left"]["setpoint"] = 24
    elif reason == "missed_wake":
        freezer.tick(timedelta(seconds=20))
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await report(after=51 if reason == "late_report" else 1)
    await report()
    restored = hub.entry.runtime_data.curves.view("left")
    assert not restored.attributes["daytime_pending"]
    assert restored.next_at == TOMORROW
    await stream(report, 60, right=5)
    assert DAYTIME not in hub.commands
    assert "daytime_until" not in hub.entry.options["temperature_curves"]["left"]


@pytest.mark.parametrize(
    ("reported", "wake", "pending"),
    [(22.5, 23, True), (23, 23, False), (23.5, 24, False)],
)
async def test_upgrade_after_wake_distinguishes_the_old_target_from_a_manual_change(
    hass, hub, curves, report, reported, wake, pending
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    # Reproduce the older options while Daytime is pending. The hub is still
    # holding 22.5 unless the user changed it while HA was down.
    old = hub.entry.options["temperature_curves"]["left"]
    raw = deepcopy(old["curve"])
    raw["points"][3]["temperature"] = 22.5
    raw["points"][4]["temperature"] = 25.5
    hass.config_entries.async_update_entry(
        hub.entry,
        minor_version=2,
        options={
            **hub.entry.options,
            "temperature_curves": {"left": {**old, "curve": raw}},
        },
    )
    hub.raw["tec"]["left"]["setpoint"] = reported
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    manager = hub.entry.runtime_data.curves
    if wake != 23:
        # Editing Wake up before reconnect must not make 23.5 look like
        # the original target simply because the new one is 24.
        edited = deepcopy(manager.view("left").attributes["curve"])
        edited["points"][3]["temperature"] = wake
        await manager.save("left", edited)
    await report(5, 0)
    restored = manager.view("left")
    assert restored.attributes["daytime_pending"] is pending
    assert [
        point["temperature"] for point in restored.attributes["curve"]["points"]
    ] == [22, 20, 21, wake, 26]
    assert hub.commands[3:] == []
    await report()
    await stream(report, 60, right=5)
    assert hub.commands[3:] == ([DAYTIME] if pending else [])
    saved = hub.entry.options["temperature_curves"]["left"]
    assert "daytime_until" not in saved and "rounded_wake" not in saved


async def test_already_empty_waits_until_wake(hub, curves, report):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 179, right=5)
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21"]
    await report()
    assert hub.commands[-1] == DAYTIME
    await stream(report, 60, right=5)
    assert hub.commands.count(DAYTIME) == 1


@pytest.mark.parametrize("signal", ["occupied", "unknown", "stale"])
async def test_latest_time_applies_daytime_without_confirmed_empty(
    hub, curves, report, advance, signal
):
    await start(curves, mode="steps", points=POINTS)
    if signal == "stale":
        # Hub telemetry continues, but neither sleep sensor clock advances.
        await advance(239)
    else:
        await stream(report, 239, right=0 if signal == "occupied" else 1)
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21", "SET LEFT 23"]
    await advance(1)
    assert hub.commands[-1] == DAYTIME
    await report()
    await report()
    assert hub.commands[3:] == [DAYTIME]


async def test_daytime_stops_once_and_saves_temperature_for_next_arrival(
    hub, curves, report
):
    await enable(hub, delay=5)
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 180)
    assert hub.commands[-1] == "SET LEFT 23"
    await report()
    assert hub.commands[-1] == DAYTIME
    await report(after=4)
    assert hub.state("climate", "left").state == "off"
    await report()
    assert hub.commands[3:] == [DAYTIME]
    await stream(report, 55, right=5)
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "left").attributes["temperature"] == 26
    await arrive(report)
    assert hub.commands[3:] == [DAYTIME, "SET BOTH 26 24"]


async def test_independent_wake_times_protect_the_later_side(hub, curves, report):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await report(0, 0, after=0)
    await enable(hub, delay=5)
    await start(curves, mode="steps", points=POINTS)
    await start(
        curves,
        side="right",
        mode="steps",
        points=((0, 24), (1, 20), (2, 21), (4, 23), (5, 26)),
    )
    await stream(report, 180)
    await report()
    assert hub.commands[-1] == DAYTIME
    assert curves.view("right").phase == "late_night"
    await stream(report, 59, right=5)
    assert hub.commands[-2:] == [DAYTIME, "CLEAR RIGHT"]
    await report(after=5)
    assert "CLEAR BOTH" not in hub.commands
    assert hub.state("climate", "right").attributes["temperature"] == 26


@pytest.mark.parametrize("source", ["climate", "external"])
@pytest.mark.parametrize("trigger", ["empty", "deadline"])
async def test_live_temperature_change_holds_until_daytime(
    hub, curves, report, source, trigger
):
    hub.raw["tec"]["right"]["control_enabled"] = True
    await report(5, 0, after=0)
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    if source == "climate":
        await hub.call("climate", "left", "set_temperature", temperature=24)
    else:
        hub.raw["tec"]["left"]["setpoint"] = 24
        await report(5, 0, after=0)

    held = curves.view("left")
    assert held.attributes["status"] == "hold"
    assert held.attributes["daytime_pending"]
    assert held.attributes["next_action"] == "off"
    assert held.attributes["next_temperature"] is None
    assert held.next_at == BEDTIME + timedelta(minutes=4)
    before = ["SET LEFT 20", "SET LEFT 21", "SET LEFT 23"]
    if source == "climate":
        before.append("SET LEFT 24")
    assert hub.commands == before
    if trigger == "empty":
        await report()
    else:
        await stream(report, 49)
        assert hub.commands == before
        assert hub.state("climate", "left").attributes["temperature"] == 24
        await report(5, 0)
    assert hub.commands == [*before, DAYTIME]
    assert hub.state("climate", "left").state == "off"
    assert hub.state("climate", "right").state == "heat_cool"
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 26}
    assert curves.view("left").phase == "daytime"
    await stream(report, 60, right=5)
    assert hub.commands == [*before, DAYTIME]


async def test_resume_morning_hold_restores_wake_temperature_and_keeps_daytime(
    hub, curves, report
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    await hub.call("climate", "left", "set_temperature", temperature=24)
    await curves.control("left", "resume")
    assert hub.commands[-2:] == ["SET LEFT 24", "SET LEFT 23"]
    resumed = curves.view("left")
    assert resumed.attributes["status"] != "hold"
    assert resumed.attributes["daytime_pending"]
    assert resumed.attributes["next_action"] == "off"
    assert resumed.next_at == BEDTIME + timedelta(minutes=4)
    await stream(report, 50)
    assert hub.commands[-1] == DAYTIME
    assert hub.entry.options["next_start_temperatures_c"] == {"left": 26}


@pytest.mark.parametrize("changed_offline", [False, True])
async def test_restore_morning_hold_checks_the_held_target_before_shutoff(
    hass, hub, curves, report, changed_offline
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    await hub.call("climate", "left", "set_temperature", temperature=24)
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    if changed_offline:
        # Even the scheduled Wake-up target differs from the confirmed hold.
        hub.raw["tec"]["left"]["setpoint"] = 23
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await report(5, 0)
    restored = hub.entry.runtime_data.curves.view("left")
    assert restored.attributes["daytime_pending"] is not changed_offline
    if not changed_offline:
        assert restored.attributes["status"] == "hold"
        assert restored.attributes["next_action"] == "off"
        assert restored.next_at == BEDTIME + timedelta(minutes=4)
    await stream(report, 49)
    assert hub.commands[4:] == ([] if changed_offline else [DAYTIME])


@pytest.mark.parametrize("action", ["stop", "off", "external_off", "reboot", "fault"])
async def test_daytime_yields_to_interventions(hub, curves, report, action):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    if action == "stop":
        await curves.control("left", action)
    elif action in {"off", "external_off"}:
        await hub.call("climate", "left", "set_temperature", temperature=24)
        assert curves.view("left").attributes["status"] == "hold"
        if action == "off":
            await hub.call("climate", "left", "turn_off")
        else:
            hub.raw["tec"]["left"]["control_enabled"] = False
    elif action == "reboot":
        hub.raw["uptime_ms"] = 5
    else:
        hub.raw["errors"]["FAN"] = 1
    await report()
    hub.raw["errors"]["FAN"] = 0
    assert not curves.view("left").attributes["daytime_pending"]
    await stream(report, 60, right=5)
    assert hub.commands.count(DAYTIME) == (1 if action == "off" else 0)
    assert "next_start_temperatures_c" not in hub.entry.options
    if action in {"off", "external_off"}:
        assert hub.state("climate", "left").state == "off"
        assert curves.view("left").attributes["status"] != "hold"


async def test_daytime_waits_for_new_occupancy_after_reconnect(hub, curves, report):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    hub.entry.runtime_data.offline()
    await report(5, 0, after=25)
    assert curves.view("left").attributes["daytime_pending"]
    assert hub.commands[-1] == "SET LEFT 23"
    await report(5, 0, after=3)
    await report()
    assert hub.commands[-1] == DAYTIME
    await stream(report, 25, right=5)
    assert hub.commands.count(DAYTIME) == 1


async def test_edit_pending_point_replaces_deadline_without_writing(
    hub, curves, report
):
    await start(curves, mode="gradual", points=POINTS)
    await stream(report, 190)
    profile = curves.view("left").attributes["curve"]
    profile["points"][-1] = {"time": "22:05", "temperature": 27}
    await curves.save("left", profile)
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=5)
    assert curves.view("left").attributes["next_temperature"] is None
    assert curves.view("left").attributes["next_action"] == "off"
    await stream(report, 109)
    assert hub.commands[-1] == "SET LEFT 23"
    await report(5, 0)
    assert hub.commands[-1] == DAYTIME
    assert hub.state("climate", "left").attributes["temperature"] == 27


async def test_cannot_remove_a_pending_daytime_point(hub, curves, report):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    current = curves.view("left")
    profile = current.attributes["curve"]
    with pytest.raises(ServiceValidationError) as err:
        await curves.save("left", {**profile, "points": profile["points"][:-1]})
    assert err.value.translation_key == "invalid_curve"
    assert curves.view("left") == current
    assert hub.entry.options["temperature_curves"]["left"]["curve"] == profile
    await report()
    assert hub.commands[3:] == [DAYTIME]


async def test_reenabling_after_wake_does_not_arm_daytime(hub, curves, report):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    await curves.control("left", "stop")
    await curves.control("left", "start")
    await stream(report, 60, right=5)
    assert hub.commands[-1] == "SET LEFT 23"
    assert curves.view("left").next_at == TOMORROW


async def test_newer_manual_target_cancels_daytime_while_queued(
    hass, hub, curves, report
):
    await start(curves, mode="steps", points=POINTS)
    await stream(report, 190)
    bed = hub.entry.runtime_data
    # Simulate a busy command channel during the departure report.
    async with bed.commands.lock:
        hub.raw["sensors"] = {"sensor1": sensor(100, 5), "sensor2": sensor(100, 5)}
        hub.push()
        await asyncio.sleep(0)
        assert not curves.view("left").attributes["daytime_pending"]
        user = asyncio.create_task(bed.set_target("left", 24))
        await asyncio.sleep(0)
    await user
    await hass.async_block_till_done()
    assert hub.commands[3:] == ["SET LEFT 24"]
