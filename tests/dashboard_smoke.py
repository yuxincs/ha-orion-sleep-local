"""Exercise a real HA dashboard against only the in-memory MQTT hub."""

import asyncio
import secrets
from datetime import timedelta
from pathlib import Path

from homeassistant.components import onboarding
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from test_homeassistant import hub as hub
from test_homeassistant import sensor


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
        await runner.communicate(password.encode())
    finally:
        stop_reporting()
    assert runner.returncode == 0
    assert hub.commands == [
        "SET LEFT 22.5",
        "CLEAR LEFT",
        "SET LEFT 22.5",
        "FAN QUIET ON",
        "CLEAR BOTH",
    ]
