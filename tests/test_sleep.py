"""Exercise both sleep trackers using elapsed seconds, without timers or devices."""

import pytest

from custom_components.orion_sleep_local.protocol import Report, Sample, Status, Zone
from custom_components.orion_sleep_local.sleep import Reading, SleepSensors


def sample(tick: int, code: int = 0, heart: int = 63, breathing: int = 14) -> Sample:
    """Construct a decoded report, with missing signals as on the wire."""
    return Sample(
        tick.to_bytes(4, "little"),
        code,
        heart if code in (0, 2, 4, 6, 7) else None,
        breathing if code in (0, 3, 4, 6, 7) else None,
    )


def feed(bed: SleepSensors, now: float, left: Report, right: Report = None) -> None:
    status = Status(
        serial="test",
        zones={"left": Zone(True, 23, 21, left), "right": Zone(False, 25, 24, right)},
        system="SYSTEM_ON",
        firmware=None,
        quiet=None,
        brightness=None,
        rgb=None,
        humidity=None,
        rssi=None,
        fault=None,
        safety_ok=None,
        check_water=None,
        uptime_ms=None,
    )
    bed.update(status, now)


def test_require_a_clock_change_even_when_empty() -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(0xFFFFFFFF, 5))
    feed(bed, 1, sample(0xFFFFFFFF, 5))
    assert bed.readings["left"] is None
    feed(bed, 2, sample(0, 5))  # A counter wrap still proves liveness.
    assert bed.readings["left"] == Reading(False)
    feed(bed, 3, None)
    feed(bed, 4, sample(1, 5))
    assert bed.readings["left"] is None
    feed(bed, 5, sample(2, 5))
    assert bed.readings["left"] == Reading(False)


def test_transient_pulse_and_frozen_clock_cannot_confirm_presence() -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(0, 5))
    feed(bed, 1, sample(1, 5))
    feed(bed, 2, sample(2))
    assert bed.readings["left"] == Reading(False)
    feed(bed, 2.5, sample(2, 5))
    feed(bed, 4, sample(3))
    feed(bed, 6.9, sample(4, 4))
    feed(bed, 7, sample(4, 6))
    assert bed.readings["left"] == Reading(False)
    feed(bed, 7.5, sample(5, 7))
    assert bed.readings["left"] == Reading(True, 63, 14)
    feed(bed, 8, sample(5, 5))
    assert bed.readings["left"] == Reading(False)


@pytest.mark.parametrize("code", [1, 255, 88])
def test_unknown_status_clears_vitals_and_resets_confirmation(code: int) -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(0))
    feed(bed, 3, sample(1))
    assert bed.readings["left"] == Reading(True, 63, 14)
    feed(bed, 3.5, sample(1, code))
    assert bed.readings["left"] == Reading()
    feed(bed, 4, sample(2, 2))
    assert bed.readings["left"] == Reading()
    feed(bed, 7, sample(3, 2))
    assert bed.readings["left"] == Reading(True, 63, None)
    feed(bed, 8, sample(4, 3))
    assert bed.readings["left"] == Reading(True, None, 14)


def test_expire_only_the_frozen_side_and_require_reconfirmation() -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(0), sample(0, 5))
    feed(bed, 3, sample(1), sample(1, 5))
    feed(bed, 17, sample(1, heart=72), sample(2, 5))
    assert bed.deadline == 18
    bed.expire(18)
    assert bed.readings == {"left": None, "right": Reading(False)}
    assert bed.deadline == 32
    feed(bed, 19, sample(2), sample(3, 5))
    assert bed.readings["left"] is None
    feed(bed, 22, sample(3), sample(4, 5))
    assert bed.readings["left"] == Reading(True, 63, 14)


def test_idle_packets_bridge_short_gaps_but_never_extend_liveness() -> None:
    bed = SleepSensors()
    feed(bed, 0, "idle")
    assert bed.readings["left"] is bed.deadline is None
    feed(bed, 1, sample(1))
    feed(bed, 2, "idle")
    feed(bed, 4, sample(2))
    feed(bed, 5, "idle")
    feed(bed, 13.9, "idle")
    assert bed.readings["left"] == Reading(True, 63, 14)
    assert bed.deadline == 14
    bed.expire(14)
    assert bed.readings["left"] is bed.deadline is None


def test_exact_echo_is_suppressed_until_signals_diverge() -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(1, 5), sample(1))
    feed(bed, 3, sample(2, 5), sample(2))
    for t in range(4, 9):
        feed(bed, t, sample(t), sample(t))
    assert bed.readings == {"left": Reading(), "right": Reading(True, 63, 14)}
    feed(bed, 9, sample(9, breathing=16), sample(9))
    assert bed.readings["left"] == Reading()
    feed(bed, 12, sample(12, breathing=16), sample(12))
    assert bed.readings["left"] == Reading(True, 63, 16)


def test_no_arbitrary_tie_breaker_for_simultaneous_detection() -> None:
    bed = SleepSensors()
    for t in range(6):
        feed(bed, t, sample(t), sample(t))
    assert bed.readings == {
        "left": Reading(True, 63, 14),
        "right": Reading(True, 63, 14),
    }
