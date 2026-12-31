"""Exercise real HA one-shot timers with a frozen clock and an in-memory MQTT bed."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_homeassistant import hub as hub

from custom_components.orion_sleep_local.const import CONF_SWAP_SLEEP_SENSORS

BEDTIME = datetime(2026, 1, 1, 22, tzinfo=UTC)
TOMORROW = BEDTIME + timedelta(days=1)
# Four changes before the next phase let a brief outage span several deadlines.
FAST_RAMP = ((0, 22), (1, 18), (2, 21), (3, 23), (5, 23))
pytestmark = pytest.mark.freeze_time(BEDTIME)


@pytest.fixture
async def curves(hass, hub):
    await hass.config.async_set_time_zone("UTC")
    hub.push()
    await hass.async_block_till_done()
    return hub.entry.runtime_data.curves


@pytest.fixture
def advance(hass, hub, freezer):
    """Keep telemetry fresh while actually firing HA's scheduled callbacks."""

    async def tick(seconds):
        while seconds:
            elapsed = min(15, seconds)
            freezer.tick(timedelta(seconds=elapsed))
            hub.push()
            async_fire_time_changed_exact(hass)
            await hass.async_block_till_done()
            seconds -= elapsed

    return tick


async def start(
    curves,
    *,
    side="left",
    mode="gradual",
    unit="°C",
    points=((0, 22), (1, 20), (2, 21), (3, 23), (5, 23)),
):
    profile = {
        "unit": unit,
        "mode": mode,
        "points": [
            {
                "time": (BEDTIME + timedelta(minutes=minute)).strftime("%H:%M"),
                "temperature": target,
            }
            for minute, target in points
        ],
    }
    await curves.save(side, profile)
    await curves.control(side, "start")


@pytest.mark.parametrize(
    ("mode", "targets"),
    [
        ("steps", [20, 21, 23]),
        ("gradual", [21, 20, 21, 22, 23]),
    ],
)
async def test_deadlines_through_wake(hub, curves, advance, mode, targets):
    await start(curves, mode=mode)
    # Starting at the reported setpoint needs no write or confirmation.
    assert not hub.commands
    first = curves.view("left")
    assert first.attributes["status"] == "following"
    assert first.next_at == BEDTIME + timedelta(seconds=30 if mode == "gradual" else 60)
    assert first.attributes["next_temperature"] == targets[0]
    await advance(180)
    assert hub.commands == [f"SET LEFT {t}" for t in targets]
    wake = curves.view("left")
    assert wake.phase == "wake_up" and wake.attributes["status"] == "waiting"
    assert wake.next_at == BEDTIME + timedelta(minutes=5)
    assert wake.attributes["next_action"] == "off"
    assert wake.attributes["next_temperature"] is None
    assert hub.state("climate", "left").attributes["temperature"] == 23
    # The final point stops the side even when its temperature is unchanged.
    await advance(120)
    assert hub.commands == [*[f"SET LEFT {t}" for t in targets], "CLEAR LEFT"]
    assert hub.state("climate", "left").state == "off"
    daytime = curves.view("left")
    assert daytime.phase == "daytime"
    assert daytime.next_at == TOMORROW
    assert daytime.attributes["next_temperature"] == 22


async def test_gradual_fahrenheit_steps_are_converted_only_for_the_hub(
    hub, curves, advance
):
    await start(
        curves,
        unit="°F",
        points=((0, 68), (1, 66), (2, 68), (3, 70), (5, 68)),
    )
    assert hub.commands == ["SET LEFT 20"]
    first = curves.view("left")
    assert first.next_at == BEDTIME + timedelta(seconds=30)
    assert first.attributes["next_temperature"] == 19.44  # 67 °F
    await advance(29)
    assert hub.commands == ["SET LEFT 20"]
    await advance(1)
    assert hub.commands[-1] == "SET LEFT 19.44"
    await advance(90)
    assert hub.commands[2:] == ["SET LEFT 18.89", "SET LEFT 19.44", "SET LEFT 20"]


async def test_sensor_swap_preserves_active_curve_and_its_deadline(
    hass, hub, curves, advance
):
    """A profile may change while the sensor options dialog is still open."""
    flow = hass.config_entries.options
    form = await flow.async_init(hub.entry.entry_id)
    await start(curves, mode="steps")
    saved = hub.entry.options["temperature_curves"]
    before = curves.view("left")
    await flow.async_configure(form["flow_id"], {CONF_SWAP_SLEEP_SENSORS: True})
    await hass.async_block_till_done()
    assert hub.entry.options["temperature_curves"] == saved
    assert hub.entry.runtime_data.curves is curves
    assert curves.view("left") == before
    assert not hub.commands
    await advance(60)
    assert hub.commands == ["SET LEFT 20"]
    await curves.control("left", "stop")
    assert hub.entry.options[CONF_SWAP_SLEEP_SENSORS] is True


async def test_fractional_step_fires_at_first_whole_second(hass, hub, curves, freezer):
    """Each one-shot timer fires on its own, with no intervening telemetry or action."""
    await start(curves, points=((0, 22), (1, 15), (2, 21), (3, 23), (5, 22)))
    expected = []
    for second, target in ((9, 21), (18, 20), (26, 19)):
        due = BEDTIME + timedelta(seconds=second)
        upcoming = hub.state("sensor", "left_curve_next")
        assert upcoming.state == due.isoformat()
        view = curves.view("left")
        assert view.next_at == due
        assert view.attributes["next_at"] == upcoming.state
        assert view.attributes["next_temperature"] == target

        freezer.move_to(due - timedelta(milliseconds=1))
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()
        assert hub.commands == expected

        freezer.move_to(due)
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()
        expected.append(f"SET LEFT {target}")
        assert hub.commands == expected


async def test_edit_replaces_pending_step_without_an_immediate_write(
    hub, curves, advance
):
    await start(curves, points=FAST_RAMP)
    await advance(10)
    profile = curves.view("left").attributes["curve"]
    profile["points"][1]["temperature"] = 24
    await curves.save("left", profile)
    assert curves.view("left").next_at == BEDTIME + timedelta(seconds=30)
    await advance(5)  # Original cooling deadline.
    assert not hub.commands
    await advance(15)
    assert hub.commands == ["SET LEFT 23"]


@pytest.mark.parametrize("source", ["climate", "external", "hold"])
async def test_override_ignores_ramp_until_named_phase(
    hass, hub, curves, advance, source
):
    await start(curves)
    if source == "climate":
        await hub.call("climate", "left", "set_temperature", temperature=24)
    elif source == "external":
        hub.raw["tec"]["left"]["setpoint"] = 24
        hub.push()
        await hass.async_block_till_done()
    else:
        await curves.control("left", "hold")
    await curves.control("left", "start")  # Repeated start cannot clear a hold.
    held = curves.view("left")
    assert held.attributes["status"] == "hold"
    assert held.next_at == BEDTIME + timedelta(minutes=1)
    assert held.attributes["next_temperature"] == 20
    expected = ["SET LEFT 24"] if source == "climate" else []
    await advance(45)
    assert hub.commands == expected
    await advance(15)
    assert hub.commands == [*expected, "SET LEFT 20"]
    assert curves.view("left").attributes["status"] == "following"


async def test_manual_shutoff_resume_and_stop(hub, curves, advance):
    await start(curves)
    await hub.call("climate", "left", "turn_off")
    await hub.call("climate", "left", "turn_on")
    await curves.control("left", "start")
    assert curves.view("left").attributes["status"] == "skipped"
    assert curves.view("left").next_at == TOMORROW
    await advance(30)
    assert hub.commands == ["CLEAR LEFT", "SET LEFT 22"]
    await curves.control("left", "resume")
    assert curves.view("left").next_at == BEDTIME + timedelta(seconds=60)
    await curves.control("left", "stop")
    await advance(60)
    assert hub.commands == ["CLEAR LEFT", "SET LEFT 22", "SET LEFT 21"]
    assert curves.view("left").attributes["status"] == "off"
    assert curves.view("left").next_at is None


async def test_external_shutoff_ends_at_the_exact_next_bedtime(hub, curves, advance):
    # Just before wake, with tomorrow's bedtime only three minutes away.
    await start(
        curves,
        mode="steps",
        points=((3, 19), (4, 20), (5, 22), (1, 23), (2, 22)),
    )
    assert curves.view("left").phase == "late_night"
    hub.raw["tec"]["left"]["control_enabled"] = False
    hub.push()
    await hub.hass.async_block_till_done()
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=3)
    await advance(180)
    assert hub.commands == ["SET LEFT 19"]
    assert curves.view("left").phase == "bedtime"


async def test_edit_moves_hold_to_the_new_phase(hub, curves, advance):
    await start(curves)
    await curves.control("left", "hold")
    profile = curves.view("left").attributes["curve"]
    profile["points"][1]["time"] = "22:02"
    profile["points"][2]["time"] = "22:03"
    profile["points"][3]["time"] = "22:04"
    await curves.save("left", profile)
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=2)
    await advance(119)
    assert not hub.commands
    await advance(1)
    assert hub.commands == ["SET LEFT 20"]


@pytest.mark.freeze_time(BEDTIME + timedelta(hours=2))
async def test_edit_across_midnight_preserves_manual_shutoff(hub, curves):
    profile = {
        "mode": "steps",
        "unit": "°C",
        "points": [
            {"time": time, "temperature": 22}
            for time in ("23:45", "01:00", "04:30", "07:00", "09:00")
        ],
    }
    await curves.save("left", profile)
    await curves.control("left", "start")
    await hub.call("climate", "left", "turn_off")
    before = curves.view("left").next_at
    profile["points"][0]["time"] = "00:05"
    await curves.save("left", profile)
    assert curves.view("left").next_at == before + timedelta(minutes=20)
    assert curves.view("left").attributes["status"] == "skipped"
    assert hub.commands == ["CLEAR LEFT"]


async def test_daytime_shutoff_keeps_the_upcoming_night_armed(hub, curves, advance):
    await start(
        curves, mode="steps", points=((1, 19), (2, 20), (3, 22), (-1, 23), (0, 21))
    )
    assert curves.view("left").phase == "wake_up"
    await hub.call("climate", "left", "turn_off")
    assert curves.view("left").next_at == BEDTIME + timedelta(minutes=1)
    await advance(60)
    assert curves.view("left").phase == "bedtime"
    assert hub.commands == ["CLEAR LEFT", "SET LEFT 19"]


@pytest.mark.parametrize("action", ["climate", "external", "clear_both"])
async def test_power_off_skips_without_reenabling(hass, hub, curves, advance, action):
    await start(curves)
    if action == "climate":
        await hub.call("climate", "left", "turn_off")
    elif action == "external":
        hub.raw["tec"]["left"]["control_enabled"] = False
        hub.push()
        await hass.async_block_till_done()
    else:
        hub.raw["tec"]["right"].update(control_enabled=True, setpoint=22)
        hub.push()
        await hass.async_block_till_done()
        await start(curves, side="right")
        await hub.call("button", "turn_off_both", "press")
        assert curves.view("right").attributes["status"] == "skipped"
    assert curves.view("left").attributes["status"] == "skipped"
    assert curves.view("left").next_at == TOMORROW
    await advance(180)
    expected = {"climate": ["CLEAR LEFT"], "external": [], "clear_both": ["CLEAR BOTH"]}
    assert hub.commands == expected[action]
    assert hub.state("climate", "left").state == "off"


async def test_enabling_midnight_waits_for_next_bedtime(hub, curves, advance):
    await start(curves, side="right")
    assert curves.view("right").attributes["status"] == "scheduled"
    assert curves.view("right").phase == "none"
    assert not curves.view("right").attributes["active"]
    assert curves.view("right").next_at == TOMORROW
    assert curves.view("right").attributes["next_temperature"] == 22
    await advance(60)
    assert not hub.commands
    assert hub.state("climate", "right").state == "off"


async def test_simultaneous_deadlines_and_independent_overrides(
    hass, hub, curves, advance
):
    hub.raw["tec"]["right"].update(control_enabled=True, setpoint=22)
    hub.push()
    await hass.async_block_till_done()
    await start(curves, points=FAST_RAMP)
    await start(
        curves, side="right", points=((0, 22), (1, 26), (2, 23), (3, 22), (5, 21))
    )
    await advance(15)
    assert sorted(hub.commands) == ["SET LEFT 21", "SET RIGHT 23"]
    await hub.call("climate", "left", "set_temperature", temperature=25)
    await advance(15)
    assert hub.commands[2:] == ["SET LEFT 25", "SET RIGHT 24"]
    assert curves.view("left").attributes["status"] == "hold"
    assert curves.view("right").attributes["status"] == "following"


@pytest.mark.parametrize("disconnect", [True, False])
async def test_short_gap_resumes_at_latest_gradual_step(
    hass, hub, curves, freezer, disconnect
):
    await start(curves, points=FAST_RAMP)
    if disconnect:
        hub.entry.runtime_data.offline()
    freezer.tick(timedelta(seconds=36))
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()
    assert curves.view("left").attributes["status"] == "reconnecting"
    assert not hub.commands
    hub.push()
    await hass.async_block_till_done()
    assert hub.commands == ["SET LEFT 20"]
    assert curves.view("left").next_at == BEDTIME + timedelta(seconds=45)


@pytest.mark.parametrize("reason", ["fault", "water", "restart", "silence"])
async def test_interruption_requires_explicit_resume(
    hass, hub, curves, freezer, advance, reason
):
    await start(curves)
    if reason == "silence":
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed_exact(hass)
    else:
        if reason == "restart":
            hub.raw["uptime_ms"] = 10
        elif reason == "water":
            hub.raw["water"]["reservoir"] = 0
        else:
            hub.raw["errors"]["FAN"] = 1
        hub.push()
    await hass.async_block_till_done()
    hub.raw["water"]["reservoir"] = 1
    hub.raw["errors"]["FAN"] = 0
    hub.push()
    await hass.async_block_till_done()
    await curves.control("left", "start")
    await advance(30)
    assert not hub.commands
    assert curves.view("left").attributes["status"] == "paused"
    assert curves.view("left").next_at is None
    await curves.control("left", "resume")
    assert hub.commands == ["SET LEFT 20" if reason == "silence" else "SET LEFT 21"]


async def test_missing_confirmation_stops_future_writes(hub, curves, advance):
    await start(curves)
    hub.auto_respond = False
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0):
        await advance(30)
    hub.auto_respond = True
    await advance(30)
    assert curves.view("left").attributes["status"] == "paused"
    assert hub.commands == ["SET LEFT 21"]


@pytest.mark.parametrize("request_off", [True, False])
async def test_queued_ramp_loses_to_newer_user_request(
    hass, hub, curves, freezer, advance, request_off
):
    await start(curves, points=FAST_RAMP)
    await advance(14)
    bed = hub.entry.runtime_data
    # A quiet-mode write owns the transaction lock when the ramp becomes due.
    hub.auto_respond = False
    busy = asyncio.create_task(bed.set_quiet(True))
    await hub.command_received.wait()
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed_exact(hass)
    await asyncio.sleep(0)
    assert curves.view("left").next_at == BEDTIME + timedelta(seconds=30)
    user = asyncio.create_task(
        bed.clear() if request_off else bed.set_target("left", 24)
    )
    await asyncio.sleep(0)
    hub.raw["fans"]["quiet_mode"] = True
    hub.auto_respond = True
    hub.push()
    await asyncio.gather(busy, user)
    await hass.async_block_till_done()
    assert hub.commands == [
        "FAN QUIET ON",
        "CLEAR BOTH" if request_off else "SET LEFT 24",
    ]
