"""Exercise a real HA dashboard against only the in-memory MQTT hub."""

import asyncio
import secrets
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from homeassistant.components import onboarding
from homeassistant.components.frontend.storage import UserStore
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from test_homeassistant import hub as hub
from test_homeassistant import sensor

from custom_components.orion_sleep_local import curve_manager


async def test_dashboard(hass, hass_client_no_auth, hass_owner_user, local_auth, hub):
    """Use a short-lived local test account and an isolated Lovelace dashboard."""
    onboarding_store = Store(
        hass, onboarding.STORAGE_VERSION, "onboarding", private=True
    )
    await onboarding_store.async_save({"done": list(onboarding.STEPS)})
    dashboard = {
        "id": "test_dashboard",
        "title": "Simulation",
        "url_path": "test-dashboard",
        "require_admin": False,
        "show_in_sidebar": True,
        "mode": "storage",
    }
    await Store(hass, 1, "lovelace_dashboards").async_save({"items": [dashboard]})
    password = secrets.token_urlsafe(24)
    await local_auth.async_add_auth("tester", password)
    login = await local_auth.async_get_or_create_credentials({"username": "tester"})
    await hass.auth.async_link_user(hass_owner_user, login)

    assert await async_setup_component(hass, "frontend", {})
    assert await async_setup_component(hass, "config", {})
    await hass.async_block_till_done()
    view = {
        "title": "Bed",
        "cards": [{"type": "custom:orion-sleep-card", "title": "Bedroom"}],
    }
    lovelace = hass.data[LOVELACE_DATA].dashboards[dashboard["url_path"]]
    await lovelace.async_save({"views": [view]})
    client = await hass_client_no_auth()
    url = client.make_url("/test-dashboard/0")
    assert url.host == "127.0.0.1"
    tick = 0

    @callback
    def report(_now=None):
        """Keep both clocks live while the browser drives the mock hub."""
        nonlocal tick
        # The first interaction lets the right sensor finish initializing.
        right_status = 5 if hub.command_received.is_set() else 1
        hub.raw["sensors"] = {
            "sensor1": sensor(tick, 0),
            "sensor2": sensor(tick, right_status),
        }
        tick = (tick + 1) % 256
        hub.push()

    report()
    await hass.async_block_till_done()

    switch = er.async_get(hass).async_get(hub.entity("switch", "follow_occupancy"))
    assert switch.device_id
    runner = await asyncio.create_subprocess_exec(
        "node",
        Path(__file__).with_name("dashboard-smoke.mjs"),
        str(url),
        switch.device_id,
        stdin=asyncio.subprocess.PIPE,
    )
    stop_reporting = async_track_time_interval(hass, report, timedelta(seconds=1))
    try:
        # Put the schedule between Bedtime and Early night. Leave HA's HTTP
        # server and MQTT reports on real time, with all deadlines in the future.
        night = (dt_util.now() + timedelta(days=1)).replace(hour=23, minute=0)
        with patch.object(curve_manager, "dt_util", wraps=dt_util) as clock:
            clock.now.return_value = night
            clock.utcnow.return_value = dt_util.as_utc(night)
            await runner.communicate(password.encode())
    finally:
        stop_reporting()
    assert runner.returncode == 0

    # Load independently of the frontend's live store, as on an HA restart.
    restored = UserStore(hass, hass_owner_user.id)
    await restored.async_load()
    prefix = "orion_sleep_local.bed_details."
    preferences = {k: v for k, v in restored.data.items() if k.startswith(prefix)}
    saved = await lovelace.async_load(False)
    second_id = saved["views"][0]["cards"][1]["card_id"]
    assert preferences == {
        f"{prefix}{switch.device_id}.view.{url.path}": False,
        f"{prefix}{switch.device_id}.card.{second_id}": True,
    }

    for side in ("left", "right"):
        profile = hub.entry.options["temperature_curves"][side]["curve"]
        assert profile["mode"] == "steps"
        points = profile["points"]
        # The physical right (HA left) keeps its afternoon point after
        # copying and removing the point from the opposite side.
        assert len(points) == (7 if side == "left" else 6)
        assert points[4]["name"] == "Snooze"
        assert points[4]["time"] == "08:00"
        assert points[5] == {"time": "09:15", "temperature": 24}
        if side == "left":
            assert points[6] == {
                "time": "14:00",
                "name": "Afternoon",
                "temperature": 25,
            }
    assert hub.commands == [
        "SET LEFT 23",
        "SET LEFT 24",  # A manual change starts a temporary override.
        "SET LEFT 23",  # Resuming restores the scheduled point.
        "CLEAR LEFT",
        # The off-side edit and dashboard reload send nothing. Power uses it once.
        "SET LEFT 22",
        "FAN QUIET ON",
        "CLEAR LEFT",
    ]
