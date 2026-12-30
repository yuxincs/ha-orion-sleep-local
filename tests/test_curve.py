"""Profiles run on synthetic clocks only, with no timers, devices or I/O."""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.orion_sleep_local.curve import PHASES, Curve, Snapshot

NY = ZoneInfo("America/New_York")


def profile(
    times=("22:00", "23:00", "03:00", "07:00", "09:00"),
    targets=(20, 21, 20, 20, 20),
    mode="steps",
    unit="°C",
):
    return {
        "mode": mode,
        "unit": unit,
        "points": [
            {"time": clock, "temperature": value}
            for clock, value in zip(times, targets, strict=True)
        ],
    }


def _assert_integer_targets(curve):
    """Numeric equality alone would accept a floating-point value like 20.0."""
    assert all(type(p.temperature) is int for p in curve.points)
    assert all(type(p["temperature"]) is int for p in curve.as_dict()["points"])


@pytest.mark.parametrize("from_storage", [False, True])
@pytest.mark.parametrize(
    ("unit", "targets"),
    [("°C", (10, 20.0, 30, 45.0, 23)), ("°F", (50, 68.0, 69, 113, 77))],
)
def test_round_trip_and_no_mutable_references(unit, targets, from_storage):
    data = profile(unit=unit, targets=targets)
    curve = Curve.parse(data, from_storage=from_storage)
    _assert_integer_targets(curve)
    original = curve.as_dict()
    assert original == data
    assert Curve.parse(original) == curve
    data["points"][0]["temperature"] = 0
    original["points"].clear()
    assert curve.as_dict() == profile(unit=unit, targets=targets)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"points": []},
        profile() | {"extra": True},
        profile() | {"mode": []},
        profile(mode="smooth"),
        profile(unit="C"),
        profile() | {"points": None},
        profile() | {"points": profile()["points"][:3]},
        profile() | {"points": profile()["points"][:4]},
        profile() | {"points": profile()["points"] * 2},
    ],
)
def test_reject_bad_profile_shape(data):
    with pytest.raises(ValueError):
        Curve.parse(data)


@pytest.mark.parametrize(
    "point",
    [None, [], {}, {"time": "23:00"}, {"time": "23:00", "temperature": 20, "extra": 0}],
)
def test_reject_bad_point_shape(point):
    data = profile()
    data["points"][1] = point
    with pytest.raises(ValueError):
        Curve.parse(data)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        "",
        "3:00",
        "03:0",
        "24:00",
        "03:60",
        "03:00:00",
        "03:00 ",
        "\uff10\uff13:\uff10\uff10",  # Full-width digits.
    ],
)
def test_require_strict_local_clock(value):
    with pytest.raises(ValueError):
        Curve.parse(profile(times=("22:00", "23:00", value, "07:00", "09:00")))


@pytest.mark.parametrize(
    "times",
    [
        ("22:00", "22:00", "02:00", "07:00", "09:00"),
        ("22:00", "00:00", "00:00", "07:00", "09:00"),
        ("22:00", "23:00", "02:00", "22:00", "23:00"),
        ("22:00", "02:00", "01:00", "07:00", "09:00"),
        ("22:00", "23:00", "02:00", "23:30", "09:00"),
    ],
)
def test_reject_non_increasing_or_multiple_day_times(times):
    with pytest.raises(ValueError):
        Curve.parse(profile(times=times))


@pytest.mark.parametrize("from_storage", [False, True])
@pytest.mark.parametrize(
    ("unit", "value"),
    [
        ("°C", None),
        ("°C", True),
        ("°C", "20"),
        ("°C", float("inf")),
        ("°C", float("nan")),
        ("°C", 9.5),
        ("°C", 45.5),
        ("°C", 20.25),
        ("°C", 20.75),
        ("°F", 49),
        ("°F", 114),
        ("°F", 68.5),
        ("°F", 10**500),
    ],
)
def test_reject_out_of_range_or_off_grid_temperature(unit, value, from_storage):
    good = 68 if unit == "°F" else 20
    raw = profile(unit=unit, targets=(good, value, good, good, good))
    with pytest.raises(ValueError):
        Curve.parse(raw, from_storage=from_storage)


@pytest.mark.parametrize("mode", ["steps", "gradual"])
def test_only_stored_celsius_profiles_round_half_degrees_up(mode):
    targets = (10.5, 20.5, 21.5, 44.5, 18.5)
    raw = profile(mode=mode, targets=targets)
    with pytest.raises(ValueError):
        Curve.parse(raw)
    restored = Curve.parse(raw, from_storage=True)
    _assert_integer_targets(restored)
    assert restored.as_dict() == profile(mode=mode, targets=(11, 21, 22, 45, 19))
    assert raw == profile(mode=mode, targets=targets)
    assert Curve.parse(restored.as_dict()) == restored
    assert Curve.parse(restored.as_dict(), from_storage=True) == restored


@pytest.mark.parametrize(
    ("night", "upgraded"),
    [
        (
            ("22:00", "23:00", "03:00", "07:00"),
            ("22:00", "23:00", "03:00", "07:00", "09:00"),
        ),
        (
            ("14:00", "17:00", "20:00", "23:00"),
            ("14:00", "17:00", "20:00", "23:00", "01:00"),
        ),
        (
            ("01:00", "03:00", "19:00", "23:30"),
            ("01:00", "03:00", "19:00", "23:30", "00:59"),
        ),
        (
            ("00:02", "10:00", "14:00", "00:01"),
            ("00:02", "10:00", "14:00", "00:00", "00:01"),
        ),
        (
            ("00:02", "23:59", "00:00", "00:01"),
            ("00:02", "23:58", "23:59", "00:00", "00:01"),
        ),
    ],
)
def test_only_stored_nights_gain_daytime(night, upgraded):
    """Daytime inherits the rounded wake target even on very long nights."""
    original = profile(times=night, targets=(23.5, 20, 21, 25.5))
    with pytest.raises(ValueError, match="five points"):
        Curve.parse(original)
    migrated = Curve.parse(original, from_storage=True)
    _assert_integer_targets(migrated)
    assert migrated.as_dict() == profile(times=upgraded, targets=(24, 20, 21, 26, 26))
    assert len(original["points"]) == 4
    assert Curve.parse(migrated.as_dict()) == migrated
    assert Curve.parse(migrated.as_dict(), from_storage=True) == migrated


def test_invalid_legacy_night_cannot_become_a_valid_profile():
    raw = profile(times=("22:00", "03:00", "23:00", "07:00"), targets=(23, 20, 21, 25))
    with pytest.raises(ValueError, match="Times must increase"):
        Curve.parse(raw, from_storage=True)


def test_require_aware_clock():
    with pytest.raises(ValueError):
        Curve.parse(profile()).at(datetime(2026, 1, 2, 22))


def test_exact_phases_across_midnight_and_daytime_hold():
    assert PHASES == ("bedtime", "early_night", "late_night", "wake_up")
    curve = Curve.parse(profile())
    start = datetime(2026, 1, 1, 22, tzinfo=NY)
    boundaries = [start + timedelta(hours=h) for h in (0, 1, 5, 9, 24)]
    targets = [20, 21, 20, 20, 20]
    for i, phase in enumerate(PHASES):
        end = boundaries[i + 1]
        expected = Snapshot(
            night=date(2026, 1, 1),
            phase=phase,
            target=targets[i],
            phase_at=boundaries[i].astimezone(UTC),
            next_at=end.astimezone(UTC),
            next_target=targets[i + 1],
            next_phase_at=end.astimezone(UTC),
            next_phase_target=targets[i + 1],
        )
        actual = curve.at(boundaries[i])
        assert actual == expected == curve.at(end - timedelta.resolution)
        assert (
            actual.phase_at.tzinfo
            is actual.next_at.tzinfo
            is actual.next_phase_at.tzinfo
            is UTC
        )
    tomorrow = curve.at(boundaries[-1])
    assert tomorrow.night == date(2026, 1, 2)
    assert tomorrow.phase == "bedtime"
    with pytest.raises(FrozenInstanceError):
        tomorrow.target = 37


def test_gradual_targets_in_both_directions_and_flat_segments():
    curve = Curve.parse(profile(mode="gradual", targets=(20, 22, 19, 19, 19)))
    start = datetime(2026, 1, 1, 22, tzinfo=UTC)
    first = curve.at(start)
    assert (first.target, first.next_target, first.next_phase_target) == (20, 21, 22)
    assert first.next_at == start + timedelta(minutes=30)
    assert first.next_phase_at == start + timedelta(hours=1)
    assert curve.at(first.next_at - timedelta.resolution) == first
    middle = curve.at(first.next_at)
    assert middle.phase == "bedtime" and middle.phase_at == start
    assert middle.target == 21 and middle.next_at == first.next_phase_at
    cooling = curve.at(middle.next_at)
    assert cooling.target == 22 and cooling.next_target == 21
    assert cooling.next_at == datetime(2026, 1, 2, 0, 20, tzinfo=UTC)
    flat = curve.at(cooling.next_phase_at)
    assert flat.target == flat.next_target == 19
    assert flat.next_at == flat.next_phase_at == datetime(2026, 1, 2, 7, tzinfo=UTC)
    wake = curve.at(flat.next_at)
    assert wake.phase == "wake_up"
    assert wake.target == 19 and wake.next_target == 20
    assert wake.next_at == start + timedelta(days=1)


@pytest.mark.parametrize(
    ("initial", "endpoint", "sequence"),
    [
        (20.5, 23, (21, 22, 23)),
        (23, 20.5, (23, 22, 21)),
        (23.5, 21.5, (24, 23, 22)),
        (21.5, 21, (22, 21)),
        (20.5, 21, (21, 21)),
    ],
)
def test_gradual_timing_uses_rounded_saved_targets(initial, endpoint, sequence):
    raw = profile(mode="gradual", targets=(initial, endpoint, 19, 19, 19))
    curve = Curve.parse(raw, from_storage=True)
    start = datetime(2026, 1, 1, 22, tzinfo=UTC)
    change = curve.at(start)
    for i, expected in enumerate(sequence[1:], 1):
        assert change.target == sequence[i - 1]
        assert change.next_target == expected
        assert change.next_at == start + timedelta(hours=i) / (len(sequence) - 1)
        change = curve.at(change.next_at)
    assert change.target == sequence[-1]
    assert change.phase == "early_night"


@pytest.mark.parametrize("latest", ["06:59", "07:00", "22:00", "23:45"])
def test_daytime_must_follow_wake_and_precede_next_bedtime(latest):
    raw = profile()
    raw["points"][-1]["time"] = latest
    with pytest.raises(ValueError):
        Curve.parse(raw)


def test_daytime_holds_wake_target_even_in_gradual_mode():
    raw = profile(mode="gradual", unit="°F", targets=(68, 66, 69, 74, 72))
    curve = Curve.parse(raw)
    assert curve.as_dict() == raw
    first = curve.at(datetime(2026, 1, 2, 3, tzinfo=NY))
    assert curve.daytime(first, NY) is None
    wake = curve.at(datetime(2026, 1, 2, 8, 45, tzinfo=NY))
    assert wake.phase == "wake_up" and wake.target == 23.33
    daytime = curve.daytime(wake, NY)
    assert daytime.phase == "daytime" and daytime.target == 22.22
    assert daytime.phase_at == datetime(2026, 1, 2, 14, tzinfo=UTC)
    assert daytime.next_at == wake.next_at == datetime(2026, 1, 3, 3, tzinfo=UTC)
    assert daytime.next_target == 20


def test_daytime_resolves_dst_gaps_and_repeated_deadlines():
    raw = profile(times=("20:00", "22:00", "23:00", "00:45", "02:15"))
    curve = Curve.parse(raw)
    wake = curve.at(datetime(2026, 3, 8, 1, tzinfo=NY))
    assert curve.daytime(wake, NY).phase_at == datetime(2026, 3, 8, 7, tzinfo=UTC)
    raw["points"][-1]["time"] = "01:15"
    curve = Curve.parse(raw)
    wake = curve.at(datetime(2026, 11, 1, 1, tzinfo=NY))
    assert curve.daytime(wake, NY).phase_at == datetime(2026, 11, 1, 5, 15, tzinfo=UTC)


def test_fahrenheit_steps_convert_individually_without_rounding_drift():
    curve = Curve.parse(
        profile(mode="gradual", unit="°F", targets=(68, 71, 68, 65, 73))
    )
    start = datetime(2026, 1, 1, 22, tzinfo=UTC)
    steps = [curve.at(start + timedelta(minutes=n)) for n in (0, 20, 40, 60)]
    assert [s.target for s in steps] == [20.0, 20.56, 21.11, 21.67]
    assert [s.next_target for s in steps] == [20.56, 21.11, 21.67, 21.11]
    assert all(s.next_phase_target == 21.67 for s in steps[:3])


@pytest.mark.parametrize(("unit", "low", "high"), [("°C", 10, 45), ("°F", 50, 113)])
def test_fractional_second_deadlines_advance_and_hit_the_endpoint(unit, low, high):
    curve = Curve.parse(
        profile(
            times=("00:00", "00:01", "00:02", "00:03", "00:04"),
            targets=(low, high, low, high, low),
            mode="gradual",
            unit=unit,
        )
    )
    start = datetime(2026, 1, 1, tzinfo=UTC)
    state = curve.at(start)
    for degree in range(low, high):
        expected = degree if unit == "°C" else round((degree - 32) * 5 / 9, 2)
        assert state.target == expected
        assert curve.at(state.next_at - timedelta.resolution) == state
        following = curve.at(state.next_at)
        assert following.target == state.next_target
        assert following.next_at > state.next_at
        state = following
    assert state.phase == "early_night" and state.target == 45
    assert state.phase_at == start + timedelta(minutes=1)


def test_spring_gap_collapses_missing_events_to_latest_phase():
    curve = Curve.parse(
        profile(
            times=("22:00", "02:10", "02:50", "07:00", "09:00"),
            targets=(20, 21, 19, 23, 21),
        )
    )
    transition = datetime(2026, 3, 8, 7, tzinfo=UTC)
    before = curve.at(datetime(2026, 3, 8, 1, 59, tzinfo=NY))
    assert before.next_at == before.next_phase_at == transition
    assert before.next_target == before.next_phase_target == 19
    after = curve.at(transition.astimezone(NY))
    assert after.phase == "late_night" and after.phase_at == transition
    assert after.night == date(2026, 3, 7)
    assert after.next_at == datetime(2026, 3, 8, 11, tzinfo=UTC)


def test_phase_time_resolves_named_events_on_the_bedtime_date():
    curve = Curve.parse(profile(times=("02:15", "03:45", "22:00", "01:15", "01:45")))
    night = date(2026, 3, 8)
    assert curve.phase_time(night, "bedtime", NY) == datetime(2026, 3, 8, 7, tzinfo=UTC)
    assert curve.phase_time(night, "wake_up", NY) == datetime(
        2026, 3, 9, 5, 15, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        curve.phase_time(night, "afternoon", NY)


def test_skipped_bedtime_preserves_hold_then_uses_the_first_effective_target():
    curve = Curve.parse(
        profile(
            times=("02:10", "02:30", "03:00", "07:00", "09:00"),
            targets=(20, 21, 19, 23, 21),
            mode="gradual",
        )
    )
    hold = curve.at(datetime(2026, 3, 7, 18, tzinfo=NY))
    assert hold.phase == "wake_up" and hold.target == 23
    assert hold.next_at == curve.phase_time(date(2026, 3, 8), "bedtime", NY)
    resumed = curve.at(hold.next_at.astimezone(NY))
    assert resumed.phase == "late_night"
    assert resumed.target == hold.next_target == 19


def test_gradual_dst_changes_use_elapsed_time():
    curve = Curve.parse(
        profile(
            times=("01:00", "04:00", "05:00", "07:00", "09:00"),
            targets=(20, 22, 21, 20, 22),
            mode="gradual",
        )
    )
    spring = curve.at(datetime(2026, 3, 8, 3, tzinfo=NY))
    assert spring.target == 21  # Halfway through two actual hours.
    assert spring.next_at == datetime(2026, 3, 8, 8, tzinfo=UTC)
    autumn = curve.at(datetime(2026, 11, 1, 1, fold=1, tzinfo=NY))
    assert autumn.target == 20  # One hour into four actual hours.
    assert autumn.next_at == datetime(2026, 11, 1, 7, tzinfo=UTC)


def test_fall_back_never_restarts_a_night():
    curve = Curve.parse(profile(times=("01:30", "01:45", "04:00", "07:00", "09:00")))
    first = datetime(2026, 11, 1, 1, 15, tzinfo=NY)
    assert curve.at(first).night == date(2026, 10, 31)
    repeated = curve.at(first.replace(fold=1))
    assert repeated.night == date(2026, 11, 1)
    assert repeated.phase == "early_night"
    assert repeated.phase_at == datetime(2026, 11, 1, 5, 45, tzinfo=UTC)
    assert repeated.next_at == datetime(2026, 11, 1, 9, tzinfo=UTC)
