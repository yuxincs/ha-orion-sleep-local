"""Exercise the curve card's HA targets and actions through a simulated hub."""

import json
from datetime import datetime

import probatio as vol
import pytest
from homeassistant.exceptions import ServiceNotSupported, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from test_curve import profile
from test_homeassistant import hub as hub

from custom_components.orion_sleep_local.const import DOMAIN


@pytest.fixture(autouse=True)
def _bedtime(hass, freezer):
    """Start during the first phase in Home Assistant's configured time zone."""
    freezer.move_to(
        datetime(2026, 1, 12, 22, 30, tzinfo=dt_util.get_default_time_zone())
    )


async def _action(hub, name, side="left", **fields):
    await hub.hass.services.async_call(
        DOMAIN,
        name,
        fields,
        target={"entity_id": hub.entity("switch", f"{side}_follow_curve")},
        blocking=True,
    )


def _phase(hub, side="left"):
    return hub.state("sensor", f"{side}_curve_phase")


async def test_curve_discovery_offline(hass, hub):
    """The six entities remain visible on the same bed before any telemetry."""
    registry = er.async_get(hass)
    device = registry.async_get(hub.entity("climate", "left")).device_id
    assert device
    for side in ("left", "right"):
        for platform, suffix, initial in (
            ("switch", "follow_curve", "off"),
            ("sensor", "curve_phase", "none"),
            ("sensor", "curve_next", "unknown"),
        ):
            key = f"{side}_{suffix}"
            entity = registry.async_get(hub.entity(platform, key))
            display = json.loads(entity.display_json_repr)
            assert display["pl"] == DOMAIN
            assert display["di"] == device
            assert display["tk"] == key
            assert hub.state(platform, key).state == initial
        attrs = _phase(hub, side).attributes
        assert attrs["status"] == "unconfigured"
        assert attrs["curve"] is None
        assert attrs["revision"] == 0


async def test_save_and_reload_both_sides(hass, hub):
    """Reload waits for a live report, then resumes only the enabled profile."""
    left = profile()
    right = profile(mode="gradual", unit="°F", targets=(68, 69, 71, 72, 68))
    await _action(hub, "save_curve", expected_revision=0, **left)
    assert _phase(hub, "right").attributes["curve"] is None
    await _action(hub, "save_curve", "right", **right)
    assert not hub.commands
    hub.push()
    await hass.async_block_till_done()
    await hub.call("switch", "left_follow_curve", "turn_on")
    assert hub.commands == ["SET LEFT 20"]
    assert hub.entry.options["temperature_curves"] == {
        "left": {
            "curve": left,
            "revision": 1,
            "enabled": True,
            "paused": False,
            "time_zone": str(dt_util.get_default_time_zone()),
        },
        "right": {
            "curve": right,
            "revision": 1,
            "enabled": False,
            "paused": False,
        },
    }

    await hass.config_entries.async_reload(hub.entry.entry_id)
    assert _phase(hub).attributes["status"] == "reconnecting"
    assert hub.state("sensor", "left_curve_next").state == "unknown"
    hub.raw["tec"]["left"]["setpoint"] = 24
    hub.push()
    await hass.async_block_till_done()
    for side, saved in hub.entry.options["temperature_curves"].items():
        attrs = _phase(hub, side).attributes
        for key in ("curve", "revision"):
            assert attrs[key] == saved[key]
    assert hub.state("switch", "left_follow_curve").state == "on"
    assert _phase(hub).attributes["status"] == "following"
    assert _phase(hub).attributes["next_temperature"] == 21
    assert hub.state("switch", "right_follow_curve").state == "off"
    assert _phase(hub, "right").attributes["status"] == "off"
    assert hub.commands == ["SET LEFT 20"]
    await _action(hub, "resume_curve")
    assert hub.commands == ["SET LEFT 20", "SET LEFT 20"]


@pytest.mark.parametrize("four_points", [False, True], ids=["v0.8.2", "four_points"])
async def test_upgrade_keeps_profiles_and_requires_explicit_resume(
    hass, hub, four_points
):
    """Legacy Follow settings are ambiguous until the first explicit Resume."""
    left = {"curve": profile(mode="gradual"), "revision": 8, "enabled": True}
    right = {
        "curve": profile(unit="°F", targets=(68, 69, 70, 72, 72)),
        "revision": 3,
        "enabled": False,
    }

    def legacy(saved, execution):
        if not four_points:
            return saved
        curve = saved["curve"]
        return {
            **saved,
            "execution": execution,
            "curve": {**curve, "points": curve["points"][:4]},
        }

    hass.config_entries.async_update_entry(
        hub.entry,
        options={
            "other": "preserved",
            "temperature_curves": {
                "left": legacy(left, "automation"),
                "right": legacy(right, "automatic"),
            },
        },
    )
    await hass.config_entries.async_reload(hub.entry.entry_id)
    hub.push()
    await hass.async_block_till_done()
    assert hub.entry.options == {
        "other": "preserved",
        "temperature_curves": {
            "left": {**left, "paused": True},
            "right": {**right, "paused": False},
        },
    }
    assert not hass.services.has_service(DOMAIN, "apply_curve")
    for side, saved in (("left", left), ("right", right)):
        attrs = _phase(hub, side).attributes
        assert "execution" not in attrs
        assert attrs["revision"] == saved["revision"]
        assert attrs["curve"] == saved["curve"]
        assert hub.state("sensor", f"{side}_curve_next").state == "unknown"
    assert _phase(hub).attributes["status"] == "paused"
    assert _phase(hub, "right").attributes["status"] == "off"
    await hub.call("switch", "left_follow_curve", "turn_on")
    assert not hub.commands
    await _action(hub, "resume_curve")
    assert _phase(hub).attributes["status"] == "following"
    assert _phase(hub).attributes["next_temperature"] == 21
    assert hub.commands == ["SET LEFT 20"]

    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    hub.push()
    await hass.async_block_till_done()
    assert _phase(hub).attributes["status"] == "following"
    assert _phase(hub, "right").attributes["status"] == "off"
    assert hub.commands == ["SET LEFT 20"]


@pytest.mark.parametrize(
    "damaged",
    [
        {"skip_until": "2026-01-13T22:00:00"},
        {"hold_until": 1234},
        {"daytime_until": "bad"},
        {"hold_until": "bad", "skip_until": "bad"},
        {"paused": 0},
        {"time_zone": "Invalid/Zone"},
    ],
)
async def test_untrusted_restore_keeps_profile_but_requires_resume(hass, hub, damaged):
    """Never interpret an unreadable override as permission to start."""
    saved = {
        "curve": profile(),
        "revision": 7,
        "enabled": True,
        "paused": False,
        "time_zone": str(dt_util.get_default_time_zone()),
        **damaged,
    }
    hass.config_entries.async_update_entry(
        hub.entry, options={"temperature_curves": {"left": saved}}
    )
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    hub.push()
    await hass.async_block_till_done()
    assert _phase(hub).attributes["status"] == "paused"
    assert _phase(hub).attributes["curve"] == profile()
    assert _phase(hub).attributes["revision"] == 7
    assert not hub.commands
    await _action(hub, "resume_curve")
    assert _phase(hub).attributes["status"] == "following"
    assert hub.commands == ["SET LEFT 20"]


async def test_follow_curve(hass, hub):
    """Editing, holding, skipping or disabling never changes the pad's power."""
    hub.push()
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await hub.call("switch", "left_follow_curve", "turn_on")
    assert err.value.translation_key == "curve_not_saved"
    await _action(hub, "save_curve", **profile())
    with pytest.raises(ServiceValidationError) as err:
        await _action(hub, "hold_curve")
    assert err.value.translation_key == "curve_inactive"
    assert not hub.commands

    await hub.call("switch", "left_follow_curve", "turn_on")
    assert hub.commands == ["SET LEFT 20"]
    assert _phase(hub).state == "bedtime"
    attrs = _phase(hub).attributes
    assert attrs["status"] == "following"
    assert attrs["planned_temperature"] == 20
    assert attrs["next_temperature"] == 21
    assert hub.state("sensor", "left_curve_next").state == attrs["next_at"]

    edited = profile(targets=(21, 21, 20, 20, 21))
    await _action(hub, "save_curve", expected_revision=1, **edited)
    with pytest.raises(ServiceValidationError) as err:
        await _action(hub, "save_curve", expected_revision=1, **profile())
    assert err.value.translation_key == "curve_changed"
    assert _phase(hub).attributes["curve"] == edited
    assert _phase(hub).attributes["planned_temperature"] == 21
    assert _phase(hub).attributes["revision"] == 2
    await _action(hub, "hold_curve")
    assert _phase(hub).attributes["status"] == "hold"
    assert hub.commands == ["SET LEFT 20"]
    await _action(hub, "resume_curve")
    assert _phase(hub).attributes["status"] == "following"
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21"]

    await _action(hub, "skip_tonight")
    await hub.call("switch", "left_follow_curve", "turn_on")
    assert _phase(hub).attributes["status"] == "skipped"
    with pytest.raises(ServiceValidationError) as err:
        await _action(hub, "hold_curve")
    assert err.value.translation_key == "curve_paused"
    await hub.call("switch", "left_follow_curve", "turn_off")
    assert _phase(hub).attributes["status"] == "off"
    assert hub.entry.options["temperature_curves"]["left"]["enabled"] is False
    assert hub.commands == ["SET LEFT 20", "SET LEFT 21"]


async def test_follow_arms_next_bedtime_without_waking_the_side(hass, hub):
    """Resume while off re-arms the next bedtime without starting early."""
    hub.push()
    await hass.async_block_till_done()
    right = profile(unit="°F", targets=(68, 69, 70, 72, 72))
    await _action(hub, "save_curve", "right", **right)
    assert _phase(hub, "right").attributes["starts_at_bedtime"]
    await hub.call("switch", "right_follow_curve", "turn_on")
    await _action(hub, "skip_tonight", "right")
    await _action(hub, "resume_curve", "right")
    attrs = _phase(hub, "right").attributes
    assert attrs["status"] == "scheduled"
    assert attrs["next_temperature"] == 20
    due = datetime(2026, 1, 13, 22, tzinfo=dt_util.get_default_time_zone())
    assert attrs["next_at"] == dt_util.as_utc(due).isoformat()
    assert hub.state("sensor", "right_curve_next").state == attrs["next_at"]
    hub.raw["tec"]["right"]["control_enabled"] = True
    hub.push()
    await hass.async_block_till_done()
    assert _phase(hub, "right").attributes["status"] == "following"
    assert _phase(hub, "right").attributes["next_at"] is not None
    assert not hub.commands
    await _action(hub, "resume_curve", "right")
    assert hub.commands == ["SET RIGHT 20"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"mode": "smooth"},
        {"unit": "C"},
        {"execution": "automation"},
        {"expected_revision": -1},
        {"expected_revision": True},
        {"points": profile()["points"][:3]},
        {"points": profile()["points"][:4]},
        {"points": profile()["points"] + profile()["points"][:2]},
        profile(times=("24:00", "23:00", "03:00", "07:00", "09:00")),
        profile(targets=(False, 21, 22, 23, 21)),
    ],
)
async def test_save_schema(hub, invalid):
    with pytest.raises(vol.Invalid):
        await _action(hub, "save_curve", **(profile() | invalid))
    assert not hub.entry.options
    assert not hub.commands


@pytest.mark.parametrize(("unit", "value"), [("°C", 20.25), ("°C", 20.5), ("°F", 68.5)])
async def test_new_fractional_curves_are_rejected(hub, unit, value):
    with pytest.raises(ServiceValidationError) as err:
        await _action(hub, "save_curve", **profile(unit=unit, targets=(value,) * 5))
    assert err.value.translation_key == "invalid_curve"
    assert not hub.entry.options
    assert not hub.commands


async def test_quiet_target(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    with pytest.raises(ServiceNotSupported):
        await hass.services.async_call(
            DOMAIN,
            "save_curve",
            profile(),
            target={"entity_id": hub.entity("switch", "quiet_mode")},
            blocking=True,
        )
    assert not hub.entry.options
    assert not hub.commands
