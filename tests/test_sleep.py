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


def test_whole_bed_presence_during_arrival_and_sensor_timeout() -> None:
    bed = SleepSensors()
    feed(bed, 0, sample(0, 5), sample(0, 5))
    assert bed.presence(0) == "unknown"
    feed(bed, 1, sample(1, 5), sample(1, 5))
    assert bed.presence(1) == "empty"
    feed(bed, 2, sample(2), sample(2, 5))
    assert bed.readings["left"] == Reading(False)
    assert bed.presence(2) == "arriving"
    feed(bed, 3, sample(3, 5), sample(3, 5))
    feed(bed, 4, "idle", sample(4, 5))
    assert bed.presence(12.9) == "empty"
    assert bed.presence(13) == "unknown"
    feed(bed, 14, None, sample(5))
    feed(bed, 17, None, sample(6))
    assert bed.presence(17) == "occupied"
    assert bed.presence(32) == "unknown"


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
    assert bed.readings == {
        "left": Reading(possible_echo=True),
        "right": Reading(True, 63, 14),
    }
    feed(bed, 9, sample(9, breathing=16), sample(9))
    assert bed.readings["left"] == Reading(possible_echo=True)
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


def empty_bed() -> SleepSensors:
    bed = SleepSensors()
    for t in (0, 1):
        feed(bed, t, sample(t, 5), sample(t, 5))
    return bed


@pytest.mark.parametrize("first,second", [("left", "right"), ("right", "left")])
def test_one_arrival_triggers_both_pads_before_rates_are_ready(first, second) -> None:
    bed = empty_bed()
    for t in range(2, 220):
        # One clock leads by a second. The second pad tracks the first
        # approximately, with a noisy stretch during acquisition.
        source = (
            sample(t, heart=63 + t % 4)
            if t >= 12
            else Sample(bytes([t]), 0, None, None)
        )
        other = sample(t, 5) if t == 2 else Sample(bytes([t]), 0, None, None)
        if t >= 13:
            offset = 17 if 15 <= t < 48 else 2
            other = sample(t, heart=63 + t % 4 + offset, breathing=15)
        left, right = (source, other) if first == "left" else (other, source)
        feed(bed, t, left, right)
        if t >= 5:
            assert bed.readings[first].occupied is True
            assert bed.readings[second] == Reading(possible_echo=True)
    feed(bed, 220, sample(220, 5), sample(220, 5))
    assert bed.readings == {"left": Reading(False), "right": Reading(False)}


def test_distinct_signals_or_an_arrival_tie_allow_both_sleepers() -> None:
    for lag, heart in ((0, 63), (1, 82)):
        bed = empty_bed()
        for t in range(2, 7):
            other = sample(t, 5) if t < 2 + lag else sample(t, heart=heart)
            feed(bed, t, sample(t), other)
        assert bed.readings == {
            "left": Reading(True, 63, 14),
            "right": Reading(True, heart, 14),
        }


def test_late_arrival_is_independent_even_if_rates_coincide() -> None:
    bed = empty_bed()
    for t in range(2, 135):
        feed(bed, t, sample(t), sample(t, 5) if t < 130 else sample(t))
    assert bed.readings["left"] == bed.readings["right"] == Reading(True, 63, 14)


@pytest.mark.parametrize("startup", [False, True])
def test_coincident_arrivals_with_different_tick_cadences_are_not_ordered(
    startup,
) -> None:
    bed = SleepSensors() if startup else empty_bed()
    for t in range(2, 10):
        # Both pads detect together, but the right clock repeats at the
        # confirmation boundary. A later confirmation isn't a later arrival.
        feed(bed, t, sample(t), sample(4 if t == 5 else t))
    assert bed.readings["left"] == bed.readings["right"] == Reading(True, 63, 14)


def test_first_borderline_pair_does_not_rule_out_sensor_overlap() -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 100):
        feed(bed, t, sample(t), sample(t, heart=68 if t == 3 else 64))
    assert bed.readings["right"] == Reading(possible_echo=True)


def test_occasional_coincidences_cannot_hide_a_genuine_second_sleeper() -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 80):
        agree = t < 8 or t % 25 == 0
        feed(bed, t, sample(t), sample(t, heart=64 if agree else 84))
    assert bed.readings["right"] == Reading(True, 84, 14)


def test_no_rates_cannot_hold_a_second_detection_indefinitely() -> None:
    bed = empty_bed()
    for t in range(2, 22):
        raw = Sample(bytes([t]), 0, None, None)
        feed(bed, t, raw, sample(t, 5) if t == 2 else raw)
    assert bed.readings["right"] == Reading(True)


@pytest.mark.parametrize(("heart", "breathing"), [(78, 15), (64, 21)])
def test_sustained_difference_releases_a_confirmed_echo(heart, breathing) -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 12):
        feed(bed, t, sample(t), sample(t, heart=65))
    assert bed.readings["right"] == Reading(possible_echo=True)
    for t in range(12, 76):
        feed(bed, t, sample(t), sample(t, heart=heart, breathing=breathing))
    assert bed.readings["right"] == Reading(True, heart, breathing)
    # A chance match later in the night must not hide a known second sleeper.
    feed(bed, 76, sample(76), sample(76))
    assert bed.readings["right"] == Reading(True, 63, 14)


def test_one_matching_pair_repeated_on_mqtt_is_only_one_observation() -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 10):
        feed(bed, t, sample(t), sample(3, heart=65))
    assert bed.readings["right"] == Reading(possible_echo=True)
    for t in range(10, 98):
        feed(bed, t, sample(t), sample(t, heart=68))
    assert bed.readings["right"] == Reading(True, 68, 14)


def test_echo_expires_when_only_moderate_differences_remain() -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 200):
        feed(bed, t, sample(t), sample(t, heart=65 if t < 10 else 68))
    assert bed.readings["right"] == Reading(True, 68, 14)


@pytest.mark.parametrize("loss", [None, "idle", "empty", "unknown"])
def test_leading_sensor_loss_cannot_leave_the_other_side_masked(loss) -> None:
    bed = empty_bed()
    feed(bed, 2, sample(2), sample(2, 5))
    for t in range(3, 9):
        feed(bed, t, sample(t), sample(t, heart=65))
    assert bed.readings["right"] == Reading(possible_echo=True)
    for t in range(9, 25):
        left = (
            sample(t, 5)
            if loss == "empty"
            else sample(t, 1)
            if loss == "unknown"
            else loss
        )
        feed(bed, t, left, sample(t, heart=65))
    assert bed.readings["right"] == Reading(True, 65, 14)
