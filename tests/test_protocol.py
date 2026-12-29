"""Exercise the wire format with synthetic Orion reports."""

import json

import pytest

from custom_components.orion_sleep_local.protocol import (
    Sample,
    Status,
    format_temperature,
    parse_status,
)

SERIAL = "Demo_01-X"
TOPIC = f"orion/{SERIAL}/out"


def payload(**fields: object) -> bytes:
    return json.dumps({"type": "status", "serial": SERIAL, **fields}).encode()


def decode(**fields: object) -> Status:
    status = parse_status(TOPIC, payload(**fields))
    assert status is not None
    return status


def packet(code: int = 0, heart: int = 63, breathing: int = 14) -> list[int]:
    header = [4, 5, 20, 19, 0, 0, 0, 0, 1, 1, 0]
    clock = [1, 2, 3, 4]
    return header + clock + [heart, breathing, code] + [0] * 6


def test_hub_and_zone_fields() -> None:
    status = decode(
        system_state="SYSTEM_ON",
        fw={"version": "2.6.2"},
        uptime_ms=123456,
        tec={
            "left": {"control_enabled": True, "setpoint": 23.75},
            "right": {"control_enabled": "false", "setpoint": 28},
        },
        temps={"ib_left": 25.2, "ib_right": 26, "ib_left_in": 27.3},
        sensors={"sensor1": packet(), "sensor2": [0] * 24},
        led={"led_brightness": 40, "r": 6, "idle_r": 15, "idle_g": 0, "idle_b": 255},
        fans={"quiet_mode": "true"},
        ambient={"humidity_filtered": 47.3},
        wifi={"rssi": -62},
        safetyOk="true",
        errors={"FAN_RPM_OUT_OF_RANGE": 0},
        water={
            "reservoir": 1,
            "ctank_left": 1,
            "ctank_right": 1,
            "ctank_left_filtered": 0,
        },
    )
    assert (status.serial, status.system, status.firmware) == (
        SERIAL,
        "SYSTEM_ON",
        "2.6.2",
    )
    assert (status.uptime_ms, status.humidity, status.rssi) == (123456, 47.3, -62)
    assert status.quiet is status.safety_ok is True
    assert status.fault is status.check_water is False
    assert (status.brightness, status.rgb) == (40, (15, 0, 255))
    left, right = status.zones["left"], status.zones["right"]
    assert (left.enabled, left.target, left.temperature) == (True, 23.75, 25.2)
    assert (right.enabled, right.target, right.temperature) == (False, 28, 26)
    assert left.report == Sample(bytes([1, 2, 3, 4]), 0, 63, 14)
    assert right.report == "idle"


@pytest.mark.parametrize("serial", ["", "+", "#", "a/b", "x" * 65, "a\n"])
def test_reject_invalid_serial_even_when_matching(serial: str) -> None:
    msg = payload(serial=serial, temps={"ib_left": 20})
    assert parse_status(f"orion/{serial}/out", msg) is None


def test_require_matching_status_telemetry() -> None:
    data = {"temps": {"ib_left": 22}}
    assert parse_status(TOPIC, payload(serial=SERIAL.lower(), **data)) is None
    assert parse_status(TOPIC, payload(type="ack", **data)) is None
    assert parse_status(TOPIC, payload(status="online")) is None
    assert parse_status(TOPIC, payload(temps={"unrecognized": 20})) is None
    assert parse_status(f"orion/{SERIAL}/in", payload(**data)) is None
    assert parse_status(TOPIC, payload(padding=" " * 65536, **data)) is None


@pytest.mark.parametrize(
    "message",
    [b"", b"[]", b"{", pytest.param(b"[" * 2000, id="deep_nesting"), b'{"type":true,}'],
)
def test_bad_json(message: bytes) -> None:
    assert parse_status(TOPIC, message) is None


def test_only_repair_known_firmware_corruption() -> None:
    message = (
        b'{"type":"status","serial":"Demo_01-X","temps":{"ib_left":nan,"ib_right":22},'
        b'"sensors":{"sensor2FirmwareVersion":"a"b\xff"},"ambient":{"humidity_filtered":-inf}}'
    )
    status = parse_status(TOPIC, bytearray(message))
    assert status is not None
    assert status.zones["left"].temperature is status.humidity is None
    assert status.zones["right"].temperature == 22
    assert (
        parse_status(TOPIC, message.replace(b"sensor2FirmwareVersion", b"other"))
        is None
    )


def test_boot_and_malformed_fields_do_not_invent_values() -> None:
    status = decode(
        temps={"ib_left": 0, "ib_right": "21"},
        tec={"left": {"control_enabled": 1, "setpoint": 99}, "right": []},
        led={"led_brightness": 101, "idle_r": False, "idle_g": 10, "idle_b": 20},
        ambient={"humidity_filtered": float("nan")},
        wifi={"rssi": 0},
        fw=[],
        fans=None,
        water={"reservoir": 1},
        uptime_ms=-1,
    )
    for zone in status.zones.values():
        assert zone.enabled is zone.target is zone.temperature is zone.report is None
    assert status.rgb is status.brightness is status.firmware is status.quiet is None
    assert status.humidity is status.rssi is status.uptime_ms is None
    assert status.fault is status.safety_ok is status.check_water is None


def test_problems_and_water_switches() -> None:
    status = decode(
        temps={"ib_left": 20},
        errors={"FAN": 1},
        safetyOk=False,
        water={"ctank_right": 0},
    )
    assert status.fault is status.check_water is True
    assert status.safety_ok is False
    assert (
        decode(temps={"ib_left": 20}, ltec_ok="false", errors={"FAN": 0}).fault is True
    )


@pytest.mark.parametrize(
    ("code", "heart", "breathing", "expected"),
    [
        (2, 63, 14, (63, None)),
        (3, 63, 14, (None, 14)),
        (4, 0, 14, (None, 14)),
        (6, 63, 255, (63, None)),
        (7, 255, 0, (None, None)),
        (5, 63, 14, (None, None)),
        (1, 63, 14, (None, None)),
        (255, 63, 14, (None, None)),
        (88, 63, 14, (None, None)),
    ],
)
def test_only_valid_vitals(code, heart, breathing, expected) -> None:
    values = packet(code, heart, breathing)
    values[1] = 6
    report = decode(sensors={"sensor2": values}).zones["right"].report
    assert isinstance(report, Sample)
    assert report.status == code
    assert (report.heart, report.breathing) == expected


@pytest.mark.parametrize(
    ("index", "value"),
    [(3, 18), (3, False), (3, 19.0), (11, -1), (12, 256), (13, True), (17, None)],
)
def test_reject_invalid_sensor_report(index, value) -> None:
    data = packet()
    data[index] = value
    status = decode(sensors={"sensor1": data, "sensor2": data[:17]})
    assert status.zones["left"].report is status.zones["right"].report is None


@pytest.mark.parametrize(
    ("value", "text"), [(10, "10"), (45, "45"), (30.5, "30.5"), (21.38889, "21.39")]
)
def test_format_temperature(value, text) -> None:
    assert format_temperature(value) == text


@pytest.mark.parametrize(
    "value", [9.999, 45.001, float("nan"), float("inf"), True, "22", None]
)
def test_reject_invalid_temperature(value) -> None:
    with pytest.raises(ValueError):
        format_temperature(value)
