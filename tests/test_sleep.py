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
    # A small change in breathing rate is still consistent with one sleeper.
    assert bed.readings["left"] == Reading(possible_echo=True)
    for t in range(13, 80):
        feed(bed, t, sample(t, breathing=21), sample(t))
    assert bed.readings["left"] == Reading(True, 63, 21)


def test_no_arbitrary_tie_breaker_for_simultaneous_detection() -> None:
    bed = SleepSensors()
    for t in range(220):
        feed(bed, t, sample(t), sample(t))
        if t:
            assert (
                bed.readings["left"]
                == bed.readings["right"]
                == Reading(possible_echo=True)
            )
            assert bed.presence(t) == "unknown"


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


def test_distinct_signals_allow_both_sleepers_even_on_a_tie() -> None:
    for lag in (0, 1):
        bed = empty_bed()
        for t in range(2, 7):
            other = sample(t, 5) if t < 2 + lag else sample(t, heart=82)
            feed(bed, t, sample(t), other)
        assert bed.readings == {
            "left": Reading(True, 63, 14),
            "right": Reading(True, 82, 14),
        }


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("gap", [1, 2])
@pytest.mark.parametrize("distinct", [False, True])
def test_brief_clear_during_overlap_preserves_order_until_independent_confirmation(
    reverse, gap, distinct
) -> None:
    bed = empty_bed()
    first, other = ("right", "left") if reverse else ("left", "right")
    for t in range(2, 40):
        primary = sample(t, 5 if 20 <= t < 20 + gap else 0)
        secondary = sample(
            t, 5 if t == 2 else 0, heart=82 if distinct and t >= 20 else 64
        )
        a, b = (secondary, primary) if reverse else (primary, secondary)
        feed(bed, t, a, b)
        if t >= 5 and not distinct:
            assert bed.readings[other].possible_echo
            assert bed.side_presence(other, t) == "arriving"
    assert bed.readings[first] == Reading(True, 63, 14)
    assert bed.readings[other] == (
        Reading(True, 82, 14) if distinct else Reading(possible_echo=True)
    )


@pytest.mark.parametrize("startup", [False, True])
def test_late_pickup_after_two_minutes_still_checks_for_overlap(startup) -> None:
    bed = SleepSensors() if startup else empty_bed()
    for t in range(2, 340):
        feed(bed, t, sample(t), sample(t, 5) if t < 130 else sample(t, heart=65))
        if t >= 130:
            assert bed.readings["left"] == Reading(True, 63, 14)
            assert bed.readings["right"] == Reading(possible_echo=True)
    feed(bed, 340, sample(340), sample(340, 5))
    for t in range(341, 345):
        feed(bed, t, sample(t), sample(t, heart=80))
    assert bed.readings["right"] == Reading(True, 80, 14)


@pytest.mark.parametrize("reverse", [False, True])
def test_first_transition_on_repeated_clock_keeps_arrival_order(reverse) -> None:
    bed = empty_bed()
    first, second = ("right", "left") if reverse else ("left", "right")
    for t in range(2, 20):
        primary = sample(1 if t == 2 else t)
        other = sample(t, 5) if t == 2 else sample(t, heart=65)
        a, b = (other, primary) if reverse else (primary, other)
        feed(bed, t, a, b)
        if t >= 5:
            assert bed.readings[first] == Reading(True, 63, 14)
            assert bed.readings[second] == Reading(possible_echo=True)


def test_one_different_pair_with_a_frozen_clock_cannot_trigger_both() -> None:
    bed = empty_bed()
    for t in range(2, 11):
        feed(bed, t, sample(2), sample(t, heart=82))
        assert not bed.readings["left"].occupied
        assert not bed.readings["right"].occupied
    for t in range(11, 40):
        feed(bed, t, sample(t), sample(t, heart=65))
        assert (
            bed.readings["left"] == bed.readings["right"] == Reading(possible_echo=True)
        )


@pytest.mark.parametrize("lag", [4, 15, 120])
def test_delayed_pickup_waits_for_rates_and_tracks_near_matches(lag) -> None:
    bed = empty_bed()
    start = 2 + lag
    for t in range(2, start + 100):
        other = sample(t, 5)
        if t >= start:
            other = (
                Sample(t.to_bytes(4), 0, None, None)
                if t < start + 10
                else sample(t, heart=65, breathing=15)
            )
        feed(bed, t, other, sample(t))
        if t >= start:
            assert bed.readings["left"] == Reading(possible_echo=True)
            assert bed.readings["right"] == Reading(True, 63, 14)
            assert bed.presence(t) == "occupied"


def test_noisy_first_readings_do_not_disable_comparison() -> None:
    bed = empty_bed()
    for t in range(2, 70):
        other = sample(t, 5) if t < 12 else sample(t, heart=82 if t < 18 else 64)
        feed(bed, t, sample(t), other)
        if t == 17:
            assert bed.readings["right"] == Reading(True, 82, 14)
    assert bed.readings["right"] == Reading(possible_echo=True)


def test_late_pulse_while_rates_settle_does_not_add_a_sleeper() -> None:
    bed = empty_bed()
    for t in range(2, 130):
        feed(bed, t, sample(t), sample(t, 5))
    for t in range(130, 145):
        other = Sample(t.to_bytes(4), 0, None, None) if t < 140 else sample(t, heart=64)
        feed(bed, t, sample(t), other)
        assert bed.readings["right"].occupied is not True
        assert bed.presence(t) == "occupied"
    feed(bed, 145, sample(145), sample(145, 5))
    assert bed.readings["right"] == Reading(False)
    # Elapsed time alone does not prove that another person arrived.
    for t in range(146, 165):
        feed(bed, t, sample(t), Sample(t.to_bytes(4), 0, None, None))
    assert bed.readings["right"] == Reading(possible_echo=True)


def test_reassessing_agreement_cannot_hide_established_independent_sleepers() -> None:
    bed = empty_bed()
    for t in range(2, 190):
        other = sample(t, 5) if t < 9 else sample(t, heart=83 if t < 72 else 63)
        feed(bed, t, sample(t), other)
        if t >= 12:
            assert bed.readings["right"].occupied is True


@pytest.mark.parametrize("gap", [16, 30, 61])
@pytest.mark.parametrize("different", [True, False])
def test_gap_requires_new_evidence_before_reusing_overlap(gap, different) -> None:
    bed = empty_bed()
    for t in range(2, 21):
        feed(bed, t, sample(t, 5) if t == 2 else sample(t, heart=65), sample(t))
    assert bed.readings["left"] == Reading(possible_echo=True)
    bed.expire(35)
    assert bed.readings == {"left": None, "right": None}
    assert bed.presence(35) == "unknown"

    start = 20 + gap
    heart = 82 if different else 65
    feed(bed, start, sample(30, heart=heart), sample(30))
    assert bed.readings == {"left": None, "right": None}
    for t in range(start + 1, start + 8):
        feed(bed, t, sample(t, heart=heart), sample(t))
    if gap > 60:
        assert (
            bed.readings["left"] == bed.readings["right"] == Reading(possible_echo=True)
        )
        for t in range(start + 8, start + 68):
            feed(bed, t, sample(t, heart=heart), sample(t))
        if not different:
            assert (
                bed.readings["left"]
                == bed.readings["right"]
                == Reading(possible_echo=True)
            )
            return
    assert bed.readings["right"] == Reading(True, 63, 14)
    if different:
        assert bed.readings["left"] == Reading(True, heart, 14)
    else:
        assert bed.readings["left"] == Reading(possible_echo=True)


def test_resuming_with_idle_packets_and_a_noisy_minute() -> None:
    bed = empty_bed()
    for t in range(2, 21):
        feed(bed, t, sample(t), sample(t, 5) if t == 2 else sample(t))
    bed.disconnect()
    feed(bed, 50, "idle", "idle")
    feed(bed, 51, "idle", sample(51))
    for t in range(52, 190):
        # A moderate difference at first, then sustained agreement beyond the
        # ordinary acquisition window. A known pair gets a longer comparison.
        feed(bed, t, sample(t), sample(t, heart=69 if t < 152 else 64))
        if t >= 55:
            assert bed.readings["right"] == Reading(possible_echo=True)
    assert bed.readings["left"] == Reading(True, 63, 14)
    assert bed.readings["right"] == Reading(possible_echo=True)


@pytest.mark.parametrize("distinct", [False, True])
@pytest.mark.parametrize("gap", [30, 61])
def test_two_previous_sleepers_need_fresh_separation_after_gap(gap, distinct) -> None:
    bed = empty_bed()
    for t in range(2, 12):
        feed(bed, t, sample(t), sample(t, heart=84))
    assert all(r.occupied for r in bed.readings.values())
    bed.disconnect()
    for offset in range(16):
        t = 11 + gap + offset
        # The returning snapshot and a few noisy pairs are insufficient.
        other = 84 if offset < 2 or (offset >= 6 and distinct) else 65
        feed(bed, t, sample(t), sample(t, heart=other))
        if 1 <= offset <= 8:
            assert (
                bed.readings["left"]
                == bed.readings["right"]
                == Reading(possible_echo=True)
            )
    if gap < 60 and distinct:
        assert all(r.occupied for r in bed.readings.values())
    else:
        assert (
            bed.readings["left"] == bed.readings["right"] == Reading(possible_echo=True)
        )


@pytest.mark.parametrize("code", [5, 1])
def test_a_clear_or_invalid_report_on_recovery_forgets_the_previous_order(code) -> None:
    bed = empty_bed()
    for t in range(2, 21):
        feed(bed, t, sample(t), sample(t, 5) if t == 2 else sample(t))
    feed(bed, 50, sample(50, code), sample(50, code))
    for t in range(51, 59):
        feed(bed, t, sample(t), sample(t))
    assert bed.readings["left"] == bed.readings["right"] == Reading(possible_echo=True)


@pytest.mark.parametrize("startup", [False, True])
def test_coincident_arrivals_with_different_tick_cadences_are_not_ordered(
    startup,
) -> None:
    bed = SleepSensors() if startup else empty_bed()
    for t in range(2, 10):
        # Both pads detect together, but the right clock repeats at the
        # confirmation boundary. A later confirmation isn't a later arrival.
        feed(bed, t, sample(t), sample(4 if t == 5 else t))
    assert bed.readings["left"] == bed.readings["right"] == Reading(possible_echo=True)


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


def test_missing_rates_do_not_confirm_a_second_sleeper_without_evidence() -> None:
    bed = empty_bed()
    for t in range(2, 212):
        raw = Sample(t.to_bytes(4), 0, None, None)
        feed(bed, t, raw, sample(t, 5) if t == 2 else raw)
    assert bed.readings["left"] == Reading(True)
    assert bed.readings["right"] == Reading(possible_echo=True)
    for t in range(212, 242):
        feed(bed, t, sample(t), sample(t, heart=82))
    assert bed.readings["right"] == Reading(True, 82, 14)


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
