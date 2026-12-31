"""Reload the integration under a frozen clock with a simulated MQTT bed."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.config_entries import STORAGE_KEY
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed_exact,
    flush_store,
)
from test_curve import profile
from test_curve_bedtime import DUE, arm
from test_curve_bedtime import idle as idle
from test_curve_runtime import BEDTIME, TOMORROW, start
from test_curve_runtime import advance as advance
from test_curve_runtime import curves as curves
from test_homeassistant import hub as hub

pytestmark = pytest.mark.freeze_time(BEDTIME)


async def _report(hub, *, retain=False):
    hub.push(retain=retain)
    await hub.hass.async_block_till_done()


async def _reload(hub, *, report=True):
    assert await hub.hass.config_entries.async_reload(hub.entry.entry_id)
    if report:
        await _report(hub)
    return hub.entry.runtime_data.curves


async def test_ha_stop_preserves_serialized_override(hass, hass_storage, hub, curves):
    """Exercise HA's stop listener and the actual JSON config-entry serializer."""
    await start(curves)
    await curves.control("left", "hold")
    hub.raw["uptime_ms"] = 8_000_000
    await _report(hub)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await flush_store(hass.config_entries._store)
    entries = hass_storage[STORAGE_KEY]["data"]["entries"]
    saved = next(item for item in entries if item["entry_id"] == hub.entry.entry_id)
    assert saved["minor_version"] == 3
    assert saved["options"]["curve_uptime_ms"] == 8_000_000
    assert saved["options"]["temperature_curves"]["left"] == {
        "curve": curves.view("left").attributes["curve"],
        "revision": 1,
        "enabled": True,
        "paused": False,
        "hold_until": DUE.isoformat(),
        "time_zone": "UTC",
    }
    assert not hub.commands


@pytest.mark.parametrize(
    ("old", "rounded"),
    [
        ((20.5, 19.5, 20.0, 21.5, 24.5), (21, 20, 20, 22, 25)),
        ((20.0, 19.0, 20.0, 21.0, 24.0), (20, 19, 20, 21, 24)),
    ],
)
@pytest.mark.parametrize("state", ["hold", "skipped", "paused"])
async def test_upgrade_writes_integer_targets_once_and_preserves_overrides(
    hass, hass_storage, hub, curves, old, rounded, state
):
    """Even profiles containing only whole-valued floats need a storage write."""
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    saved = {
        "curve": profile(targets=old, mode="gradual"),
        "revision": 6,
        "enabled": True,
        "paused": state == "paused",
    }
    if state != "paused":
        saved["time_zone"] = "UTC"
    if state == "hold":
        saved["hold_until"] = (BEDTIME + timedelta(hours=1)).isoformat()
    elif state == "skipped":
        saved["skip_until"] = TOMORROW.isoformat()
    other = {
        "curve": profile(unit="°F", targets=(68, 69, 70, 72, 73)),
        "enabled": False,
        "paused": False,
        "revision": 9,
    }
    options = {
        "other": "keep",
        "temperature_curves": {"left": saved, "right": other},
    }
    # A clean shutdown saves the clock for an armed curve. Keep it unchanged
    # so a subsequent reload tests only the profile migration.
    if state != "paused":
        options["curve_uptime_ms"] = hub.raw["uptime_ms"]
    hass.config_entries.async_update_entry(hub.entry, minor_version=2, options=options)
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await _report(hub)
    assert hub.entry.runtime_data.curves.view("left").attributes["status"] == state
    await flush_store(hass.config_entries._store)
    entries = hass_storage[STORAGE_KEY]["data"]["entries"]
    stored = next(item for item in entries if item["entry_id"] == hub.entry.entry_id)
    assert stored["minor_version"] == 3
    assert stored["options"]["other"] == "keep"
    profiles = stored["options"]["temperature_curves"]
    assert profiles["right"] == other
    assert profiles["left"] == {
        **saved,
        "curve": profile(targets=rounded, mode="gradual"),
        "revision": 7,
    }
    assert all(
        type(point["temperature"]) is int
        for point in profiles["left"]["curve"]["points"]
    )
    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update:
        restored = await _reload(hub)
        update.assert_not_called()
    assert restored.view("left").attributes["revision"] == 7
    assert restored.view("left").attributes["status"] == state
    assert not hub.commands


async def test_telemetry_and_gradual_steps_do_not_write_options(
    hass, hub, curves, advance
):
    await start(curves)
    saved = hub.entry.options
    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update:
        for index in range(1, 10):
            hub.raw["uptime_ms"] += 15000
            hub.raw["temps"]["ib_left"] = 22 + index / 10
            await advance(15)
        assert hub.commands
        assert hub.entry.options == saved
        update.assert_not_called()
        await curves.control("left", "hold")
        update.assert_called_once()


@pytest.mark.parametrize(
    "key", ["safetyOk", "water", "errors", "system_state", "tec", "uptime_ms"]
)
async def test_partial_status_cannot_arm_a_restored_start(hub, idle, advance, key):
    await arm(idle)
    original = hub.raw.pop(key)
    restored = await _reload(hub)
    assert restored.view("left").attributes["status"] == "reconnecting"
    assert restored.view("left").next_at is None
    await advance(61)
    hub.raw[key] = original
    await _report(hub)
    assert restored.view("left").next_at == TOMORROW + timedelta(minutes=1)
    assert not hub.commands


@pytest.mark.parametrize("reason", ["uptime", "safety", "zone"])
async def test_unsafe_change_during_shutdown_disarms_bedtime(
    hass, hub, idle, advance, reason
):
    await arm(idle)
    hub.raw["uptime_ms"] = 8_000_000
    await _report(hub)
    assert await hass.config_entries.async_unload(hub.entry.entry_id)
    if reason == "uptime":
        # Still above the initial 100,000 ms checkpoint, but below the last
        # report before unloading. This indicates a reboot during downtime.
        hub.raw["uptime_ms"] = 120_000
    elif reason == "safety":
        hub.raw["safetyOk"] = False
    else:
        await hass.config.async_set_time_zone("America/New_York")
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await _report(hub)
    hub.raw["safetyOk"] = True
    restored = await _reload(hub)
    assert restored.view("left").attributes["status"] == "paused"
    assert restored.view("left").next_at is None
    await advance(60)
    assert not hub.commands


async def test_waits_for_uptime_before_bedtime_even_with_identical_reports(
    hub, idle, advance
):
    await arm(idle)
    hub.raw.pop("uptime_ms")
    restored = await _reload(hub)
    assert restored.view("left").next_at is None
    hub.raw["uptime_ms"] = 105_000
    await _report(hub)
    assert restored.view("left").next_at == DUE
    await advance(60)
    assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]


@pytest.mark.parametrize("delay", [5, 63])
async def test_idle_waits_for_live_status_and_only_starts_at_future_bedtime(
    hub, idle, freezer, advance, delay
):
    await arm(idle)
    restored = await _reload(hub, report=False)
    assert restored.view("left").enabled
    assert restored.view("left").next_at is None
    await _report(hub, retain=True)
    assert restored.view("left").next_at is None
    freezer.tick(timedelta(seconds=delay))
    async_fire_time_changed_exact(hub.hass)
    await hub.hass.async_block_till_done()
    assert not hub.commands
    await _report(hub)
    assert not hub.commands
    assert restored.view("left").attributes["status"] == "scheduled"
    if delay > 60:
        # Even a few seconds late, the missed start is never retried.
        assert restored.view("left").next_at == TOMORROW + timedelta(minutes=1)
        await advance(60)
        assert not hub.commands
    else:
        assert restored.view("left").next_at == DUE
        await advance(60 - delay)
        assert hub.commands == ["SET LEFT 19", "SYSTEM ON"]


@pytest.mark.parametrize(
    ("mode", "elapsed", "deadline", "target"),
    [("gradual", 37, 60, 20), ("steps", 67, 120, 21)],
)
async def test_running_side_skips_missed_targets(
    hub, curves, freezer, advance, mode, elapsed, deadline, target
):
    await start(curves, mode=mode)
    restored = await _reload(hub, report=False)
    freezer.tick(timedelta(seconds=elapsed))
    await _report(hub)
    assert not hub.commands
    assert restored.view("left").next_at == BEDTIME + timedelta(seconds=deadline)
    await advance(deadline - elapsed)
    assert hub.commands == [f"SET LEFT {target}"]


@pytest.mark.parametrize("source", ["climate", "external", "hold"])
async def test_hold_survives_until_named_phase(hub, curves, advance, source):
    await start(curves)
    if source == "climate":
        await hub.call("climate", "left", "set_temperature", temperature=24)
    elif source == "external":
        hub.raw["tec"]["left"]["setpoint"] = 24
        await _report(hub)
    else:
        await curves.control("left", "hold")
    expected = ["SET LEFT 24"] if source == "climate" else []
    await advance(20)
    restored = await _reload(hub)
    assert restored.view("left").attributes["status"] == "hold"
    assert restored.view("left").next_at == DUE
    await advance(39)
    assert hub.commands == expected
    await advance(1)
    assert hub.commands == [*expected, "SET LEFT 20"]


async def test_expired_hold_respects_the_other_sides_manual_shutoff(
    hub, curves, freezer, advance
):
    hub.raw["tec"]["right"].update(control_enabled=True, setpoint=22)
    await _report(hub)
    await start(curves)
    await start(curves, side="right")
    await curves.control("left", "hold")
    await hub.call("climate", "right", "turn_off")
    restored = await _reload(hub, report=False)
    freezer.tick(timedelta(seconds=65))  # Miss the end of the hold.
    await _report(hub)
    assert hub.commands == ["CLEAR RIGHT"]
    assert restored.view("left").attributes["status"] == "following"
    assert restored.view("left").next_at == BEDTIME + timedelta(seconds=120)
    assert restored.view("right").attributes["status"] == "skipped"
    assert restored.view("right").next_at == TOMORROW
    await advance(55)
    assert hub.commands == ["CLEAR RIGHT", "SET LEFT 21"]


async def _save_legacy_skip(hub, idle):
    """Simulate an upcoming night skipped by an older integration version."""
    await arm(idle)
    entry = hub.entry
    assert await hub.hass.config_entries.async_unload(entry.entry_id)
    saved = entry.options["temperature_curves"]
    left = {
        **saved["left"],
        "skip_until": (TOMORROW + timedelta(minutes=1)).isoformat(),
    }
    hub.hass.config_entries.async_update_entry(
        entry, options={**entry.options, "temperature_curves": {**saved, "left": left}}
    )


async def test_legacy_skip_before_bedtime_still_blocks_start(hass, hub, idle, advance):
    await _save_legacy_skip(hub, idle)
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await _report(hub)
    restored = hub.entry.runtime_data.curves
    await advance(60)
    assert not hub.commands
    assert restored.view("left").attributes["status"] == "skipped"
    assert restored.view("left").next_at == TOMORROW + timedelta(minutes=1)


async def test_legacy_skip_expiring_while_unloaded_does_not_replay_bedtime(
    hass, hub, idle, freezer
):
    await _save_legacy_skip(hub, idle)
    freezer.move_to(TOMORROW + timedelta(seconds=65))
    assert await hass.config_entries.async_setup(hub.entry.entry_id)
    await _report(hub)
    restored = hub.entry.runtime_data.curves
    assert restored.view("left").attributes["status"] == "scheduled"
    assert restored.view("left").next_at == TOMORROW + timedelta(days=1, minutes=1)
    assert "skip_until" not in hub.entry.options["temperature_curves"]["left"]
    assert not hub.commands


async def test_follow_can_be_disabled_before_first_status(hub, idle, advance):
    await arm(idle)
    restored = await _reload(hub, report=False)
    await hub.call("switch", "left_follow_curve", "turn_off")
    assert not restored.view("left").enabled
    restarted = await _reload(hub)
    await advance(60)
    assert not hub.commands
    assert restarted.view("left").attributes["status"] == "off"


@pytest.mark.parametrize("via_ha", [False, True])
async def test_manual_stop_expires_at_original_bedtime(hub, curves, advance, via_ha):
    # Start in Late night with the next bedtime only three minutes away.
    await start(
        curves, mode="steps", points=((3, 19), (4, 20), (5, 22), (1, 23), (2, 22))
    )
    if via_ha:
        await hub.call("climate", "left", "turn_off")
    else:
        hub.raw["tec"]["left"]["control_enabled"] = False
        await _report(hub)
    expected = ["CLEAR LEFT"] if via_ha else []
    restored = await _reload(hub)
    assert restored.view("left").attributes["status"] == "skipped"
    assert restored.view("left").next_at == BEDTIME + timedelta(minutes=3)
    await advance(179)
    assert hub.commands == expected
    await advance(1)
    assert hub.commands == [*expected, "SET LEFT 19"]
    assert restored.view("left").phase == "bedtime"


@pytest.mark.parametrize("reason", ["fault", "water", "hub_restart"])
async def test_safety_pause_and_resume_both_survive_reload(
    hub, curves, advance, reason
):
    await start(curves)
    if reason == "fault":
        hub.raw["errors"]["FAN"] = 1
    elif reason == "water":
        hub.raw["water"]["reservoir"] = 0
    else:
        hub.raw["uptime_ms"] = 10
    await _report(hub)
    hub.raw["errors"]["FAN"] = 0
    hub.raw["water"]["reservoir"] = 1
    restored = await _reload(hub)
    assert restored.view("left").attributes["status"] == "paused"
    assert restored.view("left").next_at is None
    await advance(30)
    assert not hub.commands
    await restored.control("left", "resume")
    assert hub.commands == ["SET LEFT 21"]
    resumed = await _reload(hub)
    assert resumed.view("left").attributes["status"] == "following"
    await advance(30)
    assert hub.commands == ["SET LEFT 21", "SET LEFT 20"]
