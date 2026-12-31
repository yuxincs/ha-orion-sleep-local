"""Decode the local Orion status topic. Only keep fields the integration uses."""

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from .const import MAX_TEMP_C, MIN_TEMP_C, SIDES

SERIAL = re.compile(r"[A-Za-z0-9_-]{1,64}")
_STATUS_TOPIC = re.compile(rf"orion/({SERIAL.pattern})/out")
OCCUPIED_CODES = (0, 2, 3, 4, 6, 7)
_MAX_LENGTH = 65536
_NONFINITE = re.compile(r"(?<=[\[,:])\s*-?(?:nan|inf)(?=\s*[,}\]])")
_SENSOR_VERSION = re.compile(
    r'("sensor[12](?:Firmware|Hardware|Algorithm)Version"\s*:\s*)"[^,{}]{0,128}"(?=\s*[,}])'
)


@dataclass(frozen=True, slots=True)
class Sample:
    """One real-time sleep sensor report. The clock is an opaque counter."""

    clock: bytes
    status: int
    heart: int | None
    breathing: int | None


type Report = Sample | Literal["idle"] | None


@dataclass(frozen=True, slots=True)
class Zone:
    """One side, in the order used by the firmware."""

    enabled: bool | None
    target: float | None
    temperature: float | None
    report: Report = field(compare=False)

    def matches_target(self, expected: float) -> bool:
        """Compare a reported setpoint to within half a wire increment."""
        return self.target is not None and abs(self.target - expected) <= 0.005001


@dataclass(frozen=True, slots=True)
class Status:
    """Normalized hub data. Omit the changing clocks from state comparisons."""

    serial: str
    zones: dict[str, Zone]
    system: str | None
    firmware: str | None
    quiet: bool | None
    brightness: int | None
    rgb: tuple[int, int, int] | None
    humidity: float | None
    rssi: int | None
    fault: bool | None
    safety_ok: bool | None
    check_water: bool | None
    uptime_ms: int | None = field(compare=False)

    def is_off(self, side: str) -> bool:
        """Shared power can be off even when a zone is still enabled."""
        return self.zones[side].enabled is False or self.system == "SYSTEM_OFF"


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.isprintable() and 0 < len(value) <= 64:
        return value
    return None


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in ("true", "false"):
        return value == "true"
    return None


def _int(value: Any, minimum: int, maximum: int) -> int | None:
    if type(value) is int and minimum <= value <= maximum:
        return value
    return None


def _number(value: Any, minimum: float, maximum: float) -> float | None:
    if type(value) in (int, float) and minimum <= value <= maximum:
        return float(value)
    return None


def _report(values: Any) -> Report:
    if not isinstance(values, list) or len(values) < 18 or type(values[3]) is not int:
        return None
    if values[3] == 0:
        # Empty packets occur between real reports, including while booting.
        return "idle"
    if values[3] != 0x13 or any(_int(v, 0, 255) is None for v in values[11:18]):
        return None
    status = values[17]
    occupied = status in OCCUPIED_CODES
    return Sample(
        bytes(values[11:15]),
        status,
        _int(values[15], 1, 254) if occupied and status != 3 else None,
        _int(values[16], 1, 254) if occupied and status != 2 else None,
    )


def _fault(raw: dict[str, Any]) -> bool | None:
    flags = _object(raw.get("errors"))
    if any(_bool(raw.get(key)) is False for key in ("ptc_ok", "ltec_ok", "rtec_ok")):
        return True
    if not flags:
        return None
    if any(
        v is True or (type(v) is int and v != 0) or v == "true" for v in flags.values()
    ):
        return True
    return False if all(v in (0, "false") for v in flags.values()) else None


def _check_water(raw: dict[str, Any]) -> bool | None:
    water = _object(raw.get("water"))
    # Only the unfiltered switches are documented as 1 in normal operation.
    levels = [
        _int(water.get(k), 0, 255) for k in ("reservoir", "ctank_left", "ctank_right")
    ]
    if any(v is not None and v != 1 for v in levels):
        return True
    return False if None not in levels else None


def _decode(payload: str | bytes | bytearray) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else payload.decode(errors="replace")
    try:
        return _object(json.loads(text))
    except json.JSONDecodeError:
        # Some 2.6.2 reports contain bare nan/inf or a stray quote in a
        # sensor-version string. Never attempt general recovery of broken JSON.
        repaired = _SENSOR_VERSION.sub(r'\1""', _NONFINITE.sub("null", text))
        return _object(json.loads(repaired))


def parse_status(topic: str, payload: str | bytes | bytearray) -> Status | None:
    """Validate the topic and its matching live status envelope before decoding."""
    match = _STATUS_TOPIC.fullmatch(topic)
    if not match or not payload or len(payload) > _MAX_LENGTH:
        return None
    try:
        raw = _decode(payload)
    except ValueError, RecursionError:
        return None
    serial = match[1]
    if raw.get("type") != "status" or raw.get("serial") != serial:
        return None
    tec = _object(raw.get("tec"))
    temps = _object(raw.get("temps"))
    sensors = _object(raw.get("sensors"))
    if not (
        tec.keys() & {"left", "right"}
        or temps.keys() & {"ib_left", "ib_right"}
        or sensors.keys() & {"sensor1", "sensor2"}
    ):
        return None  # "online" announcements are not live telemetry.
    zones = {}
    for index, side in enumerate(SIDES, 1):
        controller = _object(tec.get(side))
        zones[side] = Zone(
            enabled=_bool(controller.get("control_enabled")),
            target=_number(controller.get("setpoint"), MIN_TEMP_C, MAX_TEMP_C),
            temperature=_number(temps.get(f"ib_{side}"), 1.01, 100),
            report=_report(sensors.get(f"sensor{index}")),
        )

    led = _object(raw.get("led"))
    red, green, blue = (_int(led.get(f"idle_{c}"), 0, 255) for c in "rgb")
    rgb = None
    if red is not None and green is not None and blue is not None:
        rgb = (red, green, blue)
    humidity = _number(_object(raw.get("ambient")).get("humidity_filtered"), 0, 100)
    return Status(
        serial=serial,
        zones=zones,
        system=_text(raw.get("system_state")),
        firmware=_text(_object(raw.get("fw")).get("version")),
        quiet=_bool(_object(raw.get("fans")).get("quiet_mode")),
        brightness=_int(led.get("led_brightness"), 0, 100),
        rgb=rgb,
        humidity=round(humidity, 1) if humidity is not None else None,
        rssi=_int(_object(raw.get("wifi")).get("rssi"), -127, -1),
        fault=_fault(raw),
        safety_ok=_bool(raw.get("safetyOk")),
        check_water=_check_water(raw),
        uptime_ms=_int(raw.get("uptime_ms"), 0, 2**64 - 1),
    )


def format_temperature(value: float) -> str:
    """Convert an HA target in Celsius to the precision accepted by the hub."""
    if _number(value, MIN_TEMP_C, MAX_TEMP_C) is None or not math.isfinite(value):
        raise ValueError("Invalid Orion target temperature")
    return f"{value:.2f}".rstrip("0").rstrip(".")
