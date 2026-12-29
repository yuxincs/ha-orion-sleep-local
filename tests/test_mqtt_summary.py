"""Exercise the live view independently of Mosquitto and wall-clock delays."""

import json
from unittest.mock import Mock

import pytest

from scripts.mqtt_summary import Summary, timestamped

TOPIC = "orion/SIM123/out"


def status(serial="SIM123", **fields):
    return json.dumps({"type": "status", "serial": serial, **fields}).encode()


async def test_half_second_reports_and_long_gap():
    lines = []
    view = Summary(lines.append)
    view.loop = Mock()
    for i in range(60):
        view.loop.time.return_value = i * 0.5
        view.message(
            TOPIC,
            status(
                system_state="SYSTEM_ON",
                uptime_ms=i * 500,
                temps={"ib_left": 20 + i / 10},
                sensors={"sensor1": [i]},
                wifi={"rssi": -60 - i},
            ),
        )
    assert lines == [f"{TOPIC}  status SYSTEM_ON"]
    view.loop.call_at.assert_called_once_with(30, view._flush, TOPIC)
    view.loop.time.return_value = 30
    view.flush()
    assert lines[-1] == f"{TOPIC}  +59 status in 29.50s  max gap 0.50s"
    view.message(TOPIC, status(system_state="SYSTEM_ON", uptime_ms=30000))
    view.loop.call_at.assert_called_with(60, view._flush, TOPIC)
    view.loop.time.return_value = 61.75
    view.message(TOPIC, status(system_state="SYSTEM_ON", uptime_ms=100))
    assert "gap 31.75s" in lines[-1] and "uptime decreased" in lines[-1]
    view.flush()
    assert len(lines) == 4


@pytest.mark.parametrize(
    "change",
    [
        {"system_state": "SYSTEM_OFF"},
        {"tec": {"left": {"control_enabled": False, "setpoint": 21}}},
        {"tec": {"left": {"control_enabled": True, "setpoint": 22}}},
        {"water": {"ctank_left": 0}},
        {"safetyOk": False},
        {"errors": {"FAN": 1}},
        {"uptime_ms": 0},
    ],
)
async def test_changes_flush_only_the_affected_bed(change):
    lines = []
    view = Summary(lines.append)
    base = {
        "system_state": "SYSTEM_ON",
        "tec": {"left": {"control_enabled": True, "setpoint": 21}},
        "uptime_ms": 1000,
    }
    for _ in range(2):
        view.message(TOPIC, status(**base))
        view.message("orion/OTHER/out", status("OTHER", **base))
    assert len(lines) == 2
    view.message(TOPIC, status(**(base | change)))
    assert len(lines) == 4
    assert lines[2].startswith(f"{TOPIC}  +1 status")
    assert lines[3].startswith(f"{TOPIC}  status") and lines[3] != lines[0]
    view.flush()
    assert lines[-1].startswith("orion/OTHER/out  +1 status")
    view.flush()
    assert len(lines) == 5


async def test_non_status_messages_are_always_individual():
    lines = []
    view = Summary(lines.append)
    for _ in range(2):
        view.message("orion/SIM123/in", b"SET LEFT 21.5")
        view.message(TOPIC, b'{"type":"ack"}')
        view.message(TOPIC, b"\xff")
        view.message(TOPIC, status("OTHER"))
        view.message(TOPIC, status(), retain=True)
    view.flush()
    assert len(lines) == 10
    assert lines[:5] == lines[5:]
    assert "command" in lines[0] and "retained" in lines[4]


async def test_grouping_can_be_disabled():
    lines = []
    view = Summary(lines.append, 0)
    for _ in range(3):
        view.message(TOPIC, status())
    view.flush()
    assert lines == [f"{TOPIC}  status"] * 3


def test_terminal_output_escapes_unprintable_characters():
    line = timestamped("one\n\x1b[2Jtwo")
    assert "\n" not in line and "\x1b" not in line
