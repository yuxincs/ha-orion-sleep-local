"""Synthetic MQTT fixtures shared by the in-memory and Mosquitto tests."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

TESTDATA = Path(__file__).resolve().parents[1] / "testdata"
STATUS = (TESTDATA / "status.json").read_text(encoding="utf-8")
REPORT_MS = 530


def _reports(segments):
    """Yield the delay before each report and its two sensor blocks."""
    template = json.loads(STATUS)["sensors"]
    sensors = {}
    tick = delay = 0
    for segment in segments:
        if "silence_s" in segment:
            # Tick HA timers even when the hub is silent. The first returning
            # report lands exactly this many seconds after the previous one.
            for _ in range(segment["silence_s"]):
                yield 1000, None
            delay = 0
            continue
        for _ in range(segment["ticks"]):
            tick += 1
            for key in ("sensor1", "sensor2"):
                sample = segment[key]
                if sample == "frozen":
                    assert key in sensors
                    continue
                if sample == "idle":
                    sensors[key] = [0] * 24
                    continue
                heart, breathing, status = sample
                frame = template[key].copy()
                frame[11:15] = tick.to_bytes(4, "little")
                frame[15:18] = [heart, breathing, status]
                sensors[key] = frame
            for _ in range(2):
                yield delay, sensors.copy()
                delay = REPORT_MS


async def sensor_reports(hass, freezer, path: Path):
    """Advance the HA clock independently of the MQTT transport."""
    segments = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    elapsed = 0
    for delay, sensors in _reports(segments):
        elapsed += delay
        freezer.tick(timedelta(milliseconds=delay))
        async_fire_time_changed_exact(hass)
        yield elapsed, sensors
