"""Round-trip manual and scheduled commands through a private loopback broker."""

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import aiomqtt
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from orion_frames import STATUS, TESTDATA, sensor_reports
from paho.mqtt.subscribeoptions import SubscribeOptions
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed_exact,
)
from test_curve_runtime import BEDTIME, start
from test_homeassistant import sensor

from custom_components.orion_sleep_local.const import (
    CONF_AUTO_OFF_DELAY,
    DOMAIN,
    STATUS_TIMEOUT,
)

HOST = "127.0.0.1"


@pytest.fixture
async def broker_port(
    socket_enabled: None, unused_tcp_port: int, tmp_path: Path
) -> AsyncIterator[int]:
    """Only connect after our own Mosquitto process has bound the loopback port."""
    executable = shutil.which("mosquitto") or shutil.which(
        "/opt/homebrew/sbin/mosquitto"
    )
    if executable is None:
        pytest.skip("Install Mosquitto to exercise the loopback MQTT test")

    config = tmp_path / "mosquitto.conf"
    await asyncio.to_thread(
        config.write_text,
        f"listener {unused_tcp_port} {HOST}\nallow_anonymous true\npersistence false\n",
    )
    broker = await asyncio.create_subprocess_exec(
        executable, "-c", str(config), cwd=tmp_path, stderr=asyncio.subprocess.PIPE
    )
    try:
        assert broker.stderr is not None
        async with asyncio.timeout(5):
            await broker.stderr.readuntil(b" running\n")
        yield unused_tcp_port
    finally:
        if broker.returncode is None:
            broker.terminate()
        await broker.wait()


def _status(left_target: float, *, running: bool = True, enabled: bool = True) -> str:
    report = json.loads(STATUS)
    report["serial"] = "SIM123"
    report["system_state"] = "SYSTEM_ON" if running else "SYSTEM_OFF"
    report["tec"]["left"].update(control_enabled=enabled, setpoint=left_target)
    report["temps"].update(ib_left=23, ib_right=24)
    return json.dumps(report)


@pytest.fixture
async def loopback(
    hass: HomeAssistant, broker_port: int
) -> AsyncIterator[tuple[MockConfigEntry, aiomqtt.Client, str]]:
    """Connect the integration and the simulated hub to our temporary listener."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": HOST, "port": broker_port, "serial": "SIM123"},
        unique_id="SIM123",
        title="Orion Sleep SIM123",
    )
    entry.add_to_hass(hass)
    async with aiomqtt.Client(
        HOST, broker_port, protocol=aiomqtt.ProtocolVersion.V5
    ) as hub:
        # MQTT normally clears the retain bit for live subscribers.
        await hub.subscribe(
            "orion/SIM123/in", options=SubscribeOptions(qos=1, retainAsPublished=True)
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        try:
            left = er.async_get(hass).async_get_entity_id(
                "climate", DOMAIN, "SIM123_left"
            )
            assert left is not None
            yield entry, hub, left
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.state is ConfigEntryState.NOT_LOADED


async def _report_until_ready(
    hass: HomeAssistant, hub: aiomqtt.Client, left: str, *, running: bool
) -> None:
    """Repeat until the integration's background subscription is ready."""
    report = _status(22, running=running, enabled=running)
    while (state := hass.states.get(left)) is None or state.attributes.get(
        "temperature"
    ) != 22:
        await hub.publish("orion/SIM123/out", report, qos=0)
        await asyncio.sleep(0.05)
    assert state.attributes["current_temperature"] == 23


@pytest.mark.freeze_time(BEDTIME, tick=True)
async def test_solo_reconnect_over_mqtt(hass, loopback, replay_clock, snapshot):
    """Exercise the dedicated MQTT client with the same solo trace as shared MQTT."""
    entry, hub, left = loopback
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=True)

    registry = er.async_get(hass)
    occupancy = [
        registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"SIM123_{side}_occupancy"
        )
        for side in ("left", "right")
    ]
    humidity = registry.async_get_entity_id("sensor", DOMAIN, "SIM123_humidity")
    assert humidity and all(occupancy)
    received = asyncio.Event()
    raw = json.loads(_status(22))
    start = raw["uptime_ms"]

    @callback
    def on_humidity(event):
        current = event.data["new_state"]
        if current and current.state == str(raw["ambient"]["humidity_filtered"]):
            received.set()

    # Change the simulated humidity with every publish, including repeated
    # sensor clocks. Wait for HA to consume that report before moving time.
    entry.async_on_unload(async_track_state_change_event(hass, [humidity], on_humidity))
    history = []
    path = TESTDATA / "occupancy" / "solo_reconnect.json"
    async for at, sensors in sensor_reports(hass, replay_clock, path):
        if sensors is not None:
            raw["sensors"] = sensors
            raw["uptime_ms"] = start + at
            raw["ambient"]["humidity_filtered"] = (
                42.5 if raw["ambient"]["humidity_filtered"] == 43.5 else 43.5
            )
            received.clear()
            async with asyncio.timeout(5):
                await hub.publish("orion/SIM123/out", json.dumps(raw), qos=0)
                await received.wait()
        await hass.async_block_till_done()
        primary, other = (hass.states.get(entity_id) for entity_id in occupancy)
        assert other.state != "on"
        pair = f"left {primary.state} | right {other.state}"
        if other.attributes.get("possible_echo"):
            pair += " (echo)"
        if not history or pair != history[-1]:
            history.append(pair)
    assert not len(hub.messages)
    assert history == snapshot


async def test_climate_round_trip(hass: HomeAssistant, loopback) -> None:
    """Verify the wire command, then confirm the change with fresh telemetry."""
    _, hub, left = loopback
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=True)
        async with asyncio.TaskGroup() as group:
            group.create_task(
                hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": left, "temperature": 21.5},
                    blocking=True,
                )
            )
            command = await anext(hub.messages)
            assert command.payload == b"SET LEFT 21.5"
            assert command.qos == 1
            assert not command.retain
            await hub.publish("orion/SIM123/out", _status(21.5), qos=1)
    await hass.async_block_till_done()
    assert hass.states.get(left).attributes["temperature"] == 21.5


@pytest.mark.freeze_time(BEDTIME, tick=True)
@pytest.mark.parametrize(
    "applied", [True, False], ids=["already-applied", "needs-retry"]
)
async def test_manual_target_after_report_gap(
    hass: HomeAssistant, loopback, freezer, monkeypatch, applied
) -> None:
    """Check the first report after a gap before retrying an unconfirmed SET."""
    entry, hub, left = loopback
    broker = entry.runtime_data.broker
    publish = broker.publish
    published = asyncio.Event()
    attempts = []

    async def track_publish(command, *, qos):
        attempts.append(command)
        await publish(command, qos=qos)
        published.set()

    monkeypatch.setattr(broker, "publish", track_publish)
    async with asyncio.TaskGroup() as group:
        async with asyncio.timeout(5):
            await _report_until_ready(hass, hub, left, running=True)
            request = group.create_task(
                hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": left, "temperature": 21.5},
                    blocking=True,
                )
            )
            first = await anext(hub.messages)
            assert first.payload == b"SET LEFT 21.5" and not first.retain
            # Advance past the report deadline only after the broker's PUBACK.
            await published.wait()

        freezer.move_to(freezer() + timedelta(seconds=STATUS_TIMEOUT + 1))
        async_fire_time_changed_exact(hass)
        await asyncio.sleep(0)
        assert hass.states.get(left).state == "unavailable"
        assert attempts == ["SET LEFT 21.5"]
        assert not request.done()

        async with asyncio.timeout(5):
            await hub.publish(
                "orion/SIM123/out", _status(21.5 if applied else 22), qos=1
            )
            if not applied:
                retry = await anext(hub.messages)
                assert retry.payload == first.payload and not retry.retain
                assert not request.done()
                await hub.publish("orion/SIM123/out", _status(21.5), qos=1)
            await request

    await hass.async_block_till_done()
    assert attempts == ["SET LEFT 21.5"] * (1 if applied else 2)
    assert not len(hub.messages)
    assert hass.states.get(left).attributes["temperature"] == 21.5


@pytest.mark.freeze_time(BEDTIME + timedelta(seconds=47), tick=True)
async def test_reload_holds_until_next_phase_on_mqtt(
    hass: HomeAssistant, loopback, freezer
) -> None:
    """Reconnect a dedicated broker client and send just the next scheduled SET."""
    entry, hub, left = loopback
    await hass.config.async_set_time_zone("UTC")
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=True)
        original = entry.runtime_data.curves
        await start(original, mode="steps")
        await original.control("left", "hold")
        assert await hass.config_entries.async_reload(entry.entry_id)
        restored = entry.runtime_data.curves
        assert restored is not original
        assert restored.view("left").next_at is None
        await _report_until_ready(hass, hub, left, running=True)
        assert restored.view("left").attributes["status"] == "hold"
        assert restored.view("left").next_at == BEDTIME + timedelta(minutes=1)
        assert not len(hub.messages)

    freezer.move_to(BEDTIME + timedelta(seconds=61))
    async_fire_time_changed_exact(hass)
    async with asyncio.timeout(5):
        command = await anext(hub.messages)
        assert command.payload == b"SET LEFT 20"
        assert command.qos == 0 and not command.retain
        await hub.publish("orion/SIM123/out", _status(20), qos=1)
        await hass.async_block_till_done()
        assert not len(hub.messages)
        assert hass.states.get(left).attributes["temperature"] == 20
        assert restored.view("left").phase == "early_night"


async def test_next_start_waits_for_power_then_confirms_each_step(hass, loopback):
    """Editing an off side must complete without publishing anything."""
    _, hub, left = loopback
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=False)
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": left, "temperature": 26},
            blocking=True,
        )
        assert hass.states.get(left).state == "off"
        assert hass.states.get(left).attributes["temperature"] == 26
        assert not len(hub.messages)
        async with asyncio.TaskGroup() as group:
            task = group.create_task(
                hass.services.async_call(
                    "climate", "turn_on", {"entity_id": left}, blocking=True
                )
            )
            for payload, running in ((b"SET LEFT 26", False), (b"SYSTEM ON", True)):
                command = await anext(hub.messages)
                assert command.payload == payload
                assert command.qos == 1 and not command.retain
                assert not task.done()
                assert hass.states.get(left).attributes["target_status"] == "pending"
                await hub.publish(
                    "orion/SIM123/out", _status(26, running=running), qos=1
                )
        assert hass.states.get(left).state == "heat_cool"
        assert hass.states.get(left).attributes["target_status"] == "reported"
        assert not len(hub.messages)


async def test_bedtime_round_trip(hass: HomeAssistant, loopback) -> None:
    """Both steps of a scheduled start use unretained QoS 0 on the wire."""
    entry, hub, left = loopback
    bed = entry.runtime_data
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=False)
        assert hass.states.get(left).state == "off"
        async with asyncio.TaskGroup() as group:
            group.create_task(
                bed.start_curve_sides(lambda: {"left": 19.5}, lambda: True)
            )
            for payload, running in ((b"SET LEFT 19.5", False), (b"SYSTEM ON", True)):
                command = await anext(hub.messages)
                assert command.payload == payload
                assert command.qos == 0
                assert not command.retain
                await hub.publish(
                    "orion/SIM123/out", _status(19.5, running=running), qos=0
                )
    await hass.async_block_till_done()
    assert hass.states.get(left).state == "heat_cool"
    assert hass.states.get(left).attributes["temperature"] == 19.5
    assert bed.data.zones["right"].enabled is False


async def test_occupancy_power_round_trip(hass: HomeAssistant, loopback, monkeypatch):
    """A departure and return use unretained QoS 0 and both reported targets."""
    entry, hub, left = loopback
    monkeypatch.setattr("custom_components.orion_sleep_local.sleep.OCCUPANCY_DELAY", 0)
    hass.config_entries.async_update_entry(entry, options={CONF_AUTO_OFF_DELAY: 1})
    switch = er.async_get(hass).async_get_entity_id(
        "switch", DOMAIN, "SIM123_follow_occupancy"
    )
    assert switch is not None
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await hass.async_block_till_done()
    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=True)
        report = json.loads(_status(22))
        report["tec"]["right"]["control_enabled"] = True
        for tick, (a, b) in enumerate(((0, 0), (0, 0), (5, 0), (5, 5))):
            report["sensors"] = {"sensor1": sensor(tick, a), "sensor2": sensor(tick, b)}
            await hub.publish("orion/SIM123/out", json.dumps(report), qos=0)
        command = await anext(hub.messages)
        assert command.payload == b"CLEAR BOTH"
        assert command.qos == 0
        assert not command.retain
        report["system_state"] = "SYSTEM_OFF"
        for zone in report["tec"].values():
            zone["control_enabled"] = False
        await hub.publish("orion/SIM123/out", json.dumps(report), qos=0)
        await hass.async_block_till_done()
        assert hass.states.get(left).state == "off"
        assert entry.runtime_data.data.zones["right"].enabled is False

        report["sensors"]["sensor1"] = sensor(4, 0)
        await hub.publish("orion/SIM123/out", json.dumps(report), qos=0)
        for payload in (b"SET BOTH 22 24", b"SYSTEM ON"):
            command = await anext(hub.messages)
            assert command.payload == payload
            assert command.qos == 0
            assert not command.retain
            for zone in report["tec"].values():
                zone["control_enabled"] = True
            if payload == b"SYSTEM ON":
                report["system_state"] = "SYSTEM_ON"
            await hub.publish("orion/SIM123/out", json.dumps(report), qos=0)
        await hass.async_block_till_done()
    assert hass.states.get(left).state == "heat_cool"
    assert entry.runtime_data.data.zones["right"].enabled is True


@pytest.mark.freeze_time(BEDTIME - timedelta(seconds=10), tick=True)
async def test_named_point_then_daytime_shutoff_on_departure(
    hass: HomeAssistant, loopback, freezer
):
    """A single per-side CLEAR cancels the final custom point and the deadline."""
    entry, hub, left = loopback
    bed = entry.runtime_data
    await hass.config.async_set_time_zone("UTC")
    bed.occupancy_power.set_enabled(True)
    updated = asyncio.Event()
    entry.async_on_unload(bed.async_add_listener(updated.set))
    tick = 0

    async def report(target, *, occupied=True, enabled=True):
        nonlocal tick
        tick += 1
        status = json.loads(_status(target, enabled=enabled))
        measured = status["temps"]["ib_left"] = 23 + tick / 10
        status["sensors"] = {
            "sensor1": sensor(tick, 0 if occupied else 5),
            "sensor2": sensor(tick, 5),
        }
        await hub.publish("orion/SIM123/out", json.dumps(status), qos=1)
        # Wait for this packet, not a timer update, before advancing the clock.
        while bed.data is None or bed.data.zones["left"].temperature != measured:
            await updated.wait()
            updated.clear()

    async def expect_command(payload):
        command = await anext(hub.messages)
        assert command.payload == payload
        assert command.qos == 0 and not command.retain

    async with asyncio.timeout(5):
        await _report_until_ready(hass, hub, left, running=True)
        await report(25.5)
        await bed.curves.save(
            "left",
            {
                "mode": "steps",
                "unit": "°C",
                "points": [
                    {"time": "22:00", "temperature": 19},
                    {"time": "22:01", "temperature": 20},
                    {"time": "22:02", "temperature": 18, "name": "Deep sleep"},
                    {"time": "22:03", "temperature": 21},
                    {"time": "22:04", "temperature": 23},
                    {"time": "22:05", "temperature": 26, "name": "Snooze"},
                    {"time": "22:06", "temperature": 22},
                ],
            },
        )
        await bed.curves.control("left", "start")

    # Keep both sensors live through the custom point and Wake-up.
    for second in range(0, 241, 10):
        freezer.tick(10)
        async_fire_time_changed_exact(hass)
        async with asyncio.timeout(5):
            target = (19, 20, 18, 21, 23)[second // 60]
            if second % 60 == 0:
                await expect_command(f"SET LEFT {target}".encode())
            await report(target)
            await hass.async_block_till_done()

    async with asyncio.timeout(5):
        assert hass.states.get(left).attributes["temperature"] == 23
        await report(23, occupied=False)
        await expect_command(b"CLEAR LEFT")
        assert hass.states.get(left).state == "heat_cool"
        assert hass.states.get(left).attributes["temperature"] == 23
        await report(23, occupied=False, enabled=False)
        await hass.async_block_till_done()
        assert hass.states.get(left).state == "off"
        assert hass.states.get(left).attributes["target_status"] == "saved"
        assert hass.states.get(left).attributes["temperature"] == 22
        assert bed.data.zones["left"].target == 23

    # No redundant whole-bed CLEAR, missed Snooze or repeated Daytime command.
    for _ in range(12):
        freezer.tick(10)
        async_fire_time_changed_exact(hass)
        async with asyncio.timeout(5):
            await report(23, occupied=False, enabled=False)
            await hass.async_block_till_done()
    assert not len(hub.messages)
    assert hass.states.get(left).state == "off"
    assert hass.states.get(left).attributes["temperature"] == 22
