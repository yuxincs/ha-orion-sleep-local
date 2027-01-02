"""Synthetic MQTT fixtures shared by the in-memory and Mosquitto tests."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

TESTDATA = Path(__file__).resolve().parents[1] / "testdata"
STATUS = (TESTDATA / "status.json").read_text(encoding="utf-8")
OVERLAP = json.loads(
    (TESTDATA / "false_double_occupancy.json").read_text(encoding="utf-8")
)
REPORT_MS = 530


def _frame(template, tick, sample):
    frame = template.copy()
    frame[11:15] = tick.to_bytes(4, "little")
    frame[15:18] = sample
    return frame


def comparison_reports(minutes: list[str]):
    """Replay only relative agreement, with invented rates and even spacing."""
    template = json.loads(STATUS)["sensors"]
    other = {"C": (66, 15, 0), "I": (71, 16, 0), "D": (81, 20, 0), "?": (0, 0, 0)}
    previous = tick = 0
    for minute, comparisons in enumerate(minutes):
        for index, code in enumerate(comparisons):
            tick += 1
            at = minute * 60_000 + index * 60_000 // len(comparisons)
            yield (
                at - previous,
                {
                    "sensor1": _frame(template["sensor1"], tick, (64, 14, 0)),
                    "sensor2": _frame(template["sensor2"], tick, other[code]),
                },
            )
            previous = at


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
                sensors[key] = _frame(template[key], tick, sample)
            for _ in range(2):
                yield delay, sensors.copy()
                delay = REPORT_MS


async def sensor_reports(hass, freezer, source: Path | list[str]):
    """Advance the HA clock independently of the MQTT transport."""
    if isinstance(source, Path):
        segments = json.loads(
            await asyncio.to_thread(source.read_text, encoding="utf-8")
        )
        reports = _reports(segments)
    else:
        reports = comparison_reports(source)
    elapsed = 0
    for delay, sensors in reports:
        elapsed += delay
        freezer.tick(timedelta(milliseconds=delay))
        async_fire_time_changed_exact(hass)
        yield elapsed, sensors
