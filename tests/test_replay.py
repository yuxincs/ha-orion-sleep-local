"""Replay synthetic Orion reports through a newly paired Home Assistant bed."""

import asyncio
import json

import pytest
from orion_frames import OVERLAP, STATUS, TESTDATA, comparison_reports, sensor_reports
from test_homeassistant import IN, OUT, Hub
from test_homeassistant import paired_hub as paired_hub

from custom_components.orion_sleep_local.const import DOMAIN
from custom_components.orion_sleep_local.protocol import parse_status
from custom_components.orion_sleep_local.sleep import SleepSensors

pytestmark = pytest.mark.freeze_time("2026-02-02 06:58:30+00:00")


def pad(hub: Hub, side: str) -> str:
    """Summarize only public entity state, preserving unknown vs unavailable."""
    occupancy = hub.state("binary_sensor", f"{side}_occupancy")
    heart = hub.state("sensor", f"{side}_heart").state
    breathing = hub.state("sensor", f"{side}_breathing").state
    echo = occupancy.attributes.get("possible_echo")
    if echo:
        assert occupancy.state == heart == breathing == "unknown"
    return f"{side} {occupancy.state}{' (echo)' if echo else ''} {heart}/{breathing}"


async def replay(hub: Hub, freezer, source):
    """Snapshot every change, including short-lived errors between checkpoints."""
    start = hub.raw["uptime_ms"]
    previous = None
    history = []
    sent = 0
    async for at, sensors in sensor_reports(hub.hass, freezer, source):
        if sensors is not None:
            hub.raw["uptime_ms"] = start + at
            hub.raw["sensors"] = sensors
            if hub.raw["system_state"] == "PENDING_ON":
                hub.raw["system_state"] = "SYSTEM_ON"
            hub.push()
        await hub.hass.async_block_till_done()

        stamp = f"{at / 1000:6.2f}s"
        state = " | ".join(
            (
                pad(hub, "left"),
                pad(hub, "right"),
                hub.state("sensor", "system").state,
                hub.state("climate", "left").state,
                hub.state("climate", "right").state,
            )
        )
        phase = hub.state("sensor", "left_curve_phase")
        if phase.state != "none":
            state += f" | {phase.state} ({phase.attributes['status']})"
        if state != previous:
            history.append(f"{stamp}  {state}")
            previous = state
        for command in hub.commands[sent:]:
            history.append(f"{stamp}  MQTT {command}")
        sent = len(hub.commands)
    return history


@pytest.mark.parametrize(
    "path", sorted((TESTDATA / "occupancy").glob("*.json")), ids=lambda path: path.stem
)
async def test_occupancy(path, paired_hub, mqtt_mock, replay_clock, snapshot):
    """Only confirmed sleepers can start their corresponding idle zones."""
    paired_hub.raw["tec"]["left"]["control_enabled"] = False
    history = await replay(paired_hub, replay_clock, path)
    expected = {
        "brief_clear": ["SET RIGHT 24"],
        "cold_overlap": [],
        "delayed_pickup": ["SET LEFT 22"],
        "late_pickup": ["SET LEFT 22", "CLEAR LEFT"],
        "noisy_return": ["SET LEFT 22"],
        "second_sleeper": ["SET RIGHT 24", "SET LEFT 22"],
        "sensor_liveness": [],
        "simultaneous_pickup": ["SET RIGHT 24", "CLEAR RIGHT"],
        "solo_reconnect": ["SET RIGHT 24"],
        "stalled_arrival": ["SET RIGHT 24", "CLEAR RIGHT"],
    }
    assert paired_hub.commands == expected[path.stem]
    assert mqtt_mock.async_publish.call_count == len(paired_hub.commands)
    assert history == snapshot


@pytest.mark.parametrize("case,windows", [("one_sleeper", 79), ("two_sleepers", 7)])
def test_recorded_restarts(case, windows):
    """Start with no arrival order at every minute of the redacted recording."""
    assert set(OVERLAP) == {"one_sleeper", "two_sleepers"}
    minutes = OVERLAP[case]
    assert len(minutes) == windows + 2
    assert all(row and set(row) <= set("CID?") for row in minutes)
    raw = json.loads(STATUS)
    for start in range(windows):
        bed = SleepSensors()
        elapsed = 0
        for delay, sensors in comparison_reports(minutes[start : start + 3]):
            elapsed += delay
            raw["sensors"] = sensors
            status = parse_status(OUT, json.dumps(raw))
            assert status is not None
            bed.update(status, elapsed / 1000)
            if case == "one_sleeper" and elapsed:
                # Neither pad has priority. Catch even a transient false start.
                assert all(
                    r and r.possible_echo and r.occupied is None
                    for r in bed.readings.values()
                ), (start, elapsed)
        if case == "two_sleepers":
            assert all(r and r.occupied for r in bed.readings.values()), start


async def test_false_double_occupancy(paired_hub, mqtt_mock, replay_clock, snapshot):
    """Replay the longest initial run of distinct solo readings through HA."""
    paired_hub.raw["tec"]["left"]["control_enabled"] = False
    minutes = OVERLAP["one_sleeper"][73:76]
    history = await replay(paired_hub, replay_clock, minutes)
    assert not paired_hub.commands
    mqtt_mock.async_publish.assert_not_called()
    assert history == snapshot


async def test_follow_occupancy(paired_hub, mqtt_mock, replay_clock, snapshot):
    """A sleeper on the opposite side starts that zone without canceling shutoff."""
    bed = paired_hub
    bed.raw["system_state"] = "SYSTEM_OFF"
    bed.raw["tec"]["left"]["control_enabled"] = False
    bed.push()
    await bed.hass.async_block_till_done()
    await bed.call("climate", "right", "set_temperature", temperature=27)
    mqtt_mock.async_publish.assert_not_called()

    history = await replay(bed, replay_clock, TESTDATA / "power_cycle.json")
    assert bed.commands == [
        "SET RIGHT 27",
        "SYSTEM ON",
        "SET LEFT 22",
        "CLEAR RIGHT",
        "CLEAR LEFT",
    ]
    for call in mqtt_mock.async_publish.call_args_list:
        assert call.args[0] == IN and call.args[2:] == (0, False)
    assert history == snapshot


async def test_daytime_waits_for_both_sleepers(
    hass, paired_hub, replay_clock, snapshot
):
    """A gap spanning the morning and one clear pad cannot trigger Daytime."""
    await hass.config.async_set_time_zone("UTC")
    bed = paired_hub
    bed.push()
    await hass.async_block_till_done()
    profile = json.loads(
        await asyncio.to_thread(
            (TESTDATA / "schedule.json").read_text, encoding="utf-8"
        )
    )
    await hass.services.async_call(
        DOMAIN,
        "save_curve",
        profile,
        target={"entity_id": bed.entity("switch", "left_follow_curve")},
        blocking=True,
    )
    await bed.call("switch", "left_follow_curve", "turn_on")
    assert not bed.commands

    history = await replay(
        bed, replay_clock, TESTDATA / "occupancy" / "second_sleeper.json"
    )
    assert bed.commands == ["SET RIGHT 24", "SET LEFT 23", "SET LEFT 25", "CLEAR LEFT"]
    assert bed.state("climate", "right").state == "heat_cool"
    assert history == snapshot(name="timeline")
    assert bed.state("sensor", "left_curve_phase") == snapshot(name="daytime")
    assert bed.state("climate", "left") == snapshot(name="next-start")
