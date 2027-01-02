"""Drive Home Assistant platform entities with a simulated bed and a mock broker."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components import mqtt
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from orion_frames import STATUS
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
)

from custom_components.orion_sleep_local.const import CONF_SWAP_SLEEP_SENSORS, DOMAIN
from custom_components.orion_sleep_local.diagnostics import (
    async_get_config_entry_diagnostics,
)

SERIAL = "SIMULATED_HUB"
IN = f"orion/{SERIAL}/in"
OUT = f"orion/{SERIAL}/out"


def sensor(tick: int, status: int) -> list[int]:
    header = [4, 5, 20, 19, 0, 0, 14, 0, 1, 1, 0]
    return header + [tick, 0, 0, 0, 68, 15, status] + [0] * 6


class Hub:
    """An in-memory device which only talks to pytest's mock MQTT component."""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self.entry: config_entries.ConfigEntry
        self.commands = []
        self.auto_respond = True
        self.command_received = asyncio.Event()
        self.raw = json.loads(STATUS)

    @asynccontextmanager
    async def connected(self):
        """Respond on the command topic for the lifetime of this entry."""
        unsubscribe = await mqtt.async_subscribe(self.hass, IN, self.respond, qos=1)
        await self.hass.async_block_till_done()
        try:
            yield
        finally:
            unsubscribe()
            await self.hass.config_entries.async_unload(self.entry.entry_id)

    def entity(self, platform, key):
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{SERIAL}_{key}"
        )
        assert entity_id
        return entity_id

    def state(self, platform, key):
        state = self.hass.states.get(self.entity(platform, key))
        assert state is not None
        return state

    async def call(self, platform, key, action, **kwargs):
        await self.hass.services.async_call(
            platform,
            action,
            {"entity_id": self.entity(platform, key), **kwargs},
            blocking=True,
        )

    def push(self, *, retain=False):
        async_fire_mqtt_message(
            self.hass, OUT, json.dumps(self.raw), qos=0, retain=retain
        )

    @callback
    def respond(self, message):
        self.commands.append(message.payload)
        self.command_received.set()
        if not self.auto_respond:
            return
        tec = self.raw["tec"]
        match message.payload.split():
            case ["SET", side, *values]:
                sides = ["left", "right"] if side == "BOTH" else [side.lower()]
                for key, value in zip(sides, values, strict=True):
                    tec[key].update(control_enabled=True, setpoint=float(value))
            case ["CLEAR", side]:
                for key, values in tec.items():
                    if side in ("BOTH", key.upper()):
                        values["control_enabled"] = False
            case ["SYSTEM", "ON"]:
                self.raw["system_state"] = "PENDING_ON"
            case ["FAN", "QUIET", mode]:
                self.raw["fans"]["quiet_mode"] = mode == "ON"
            case ["IB", "DIMMER", value]:
                self.raw["led"]["led_brightness"] = int(value)
            case ["IB", "RGB", *channels]:
                for channel, value in zip("rgb", channels, strict=True):
                    self.raw["led"]["idle_" + channel] = int(value)
            case _:
                pytest.fail(f"Unexpected command {message.payload}")
        self.push()


@pytest.fixture
async def hub(hass, mqtt_mock):
    bed = Hub(hass)
    bed.entry = MockConfigEntry(
        domain=DOMAIN, unique_id=SERIAL, title="Test bed", data={"serial": SERIAL}
    )
    bed.entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(bed.entry.entry_id)
    async with bed.connected():
        yield bed


@pytest.fixture
async def paired_hub(hass, mqtt_mock):
    """Add a new bed through the shared MQTT config flow and use its defaults."""
    bed = Hub(hass)
    flow = hass.config_entries.flow
    menu = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    form = await flow.async_configure(menu["flow_id"], {"next_step_id": "shared"})
    hass.loop.call_soon(bed.push)
    result = await flow.async_configure(form["flow_id"], {"serial": SERIAL})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    bed.entry = result["result"]
    async with bed.connected():
        yield bed


async def test_card_entity_discovery(hass, hub):
    """The frontend can group both zones and identify every control and reading."""
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, SERIAL), hub.entry.entry_id
    )
    registry = er.async_get(hass)
    keys_by_platform = {
        "climate": ("left", "right"),
        "sensor": (
            "left_temperature",
            "left_heart",
            "left_breathing",
            "right_temperature",
            "right_heart",
            "right_breathing",
            "humidity",
            "system",
        ),
        "binary_sensor": (
            "left_occupancy",
            "right_occupancy",
            "fault",
            "safety_problem",
            "check_water",
        ),
        "switch": ("quiet_mode", "follow_occupancy"),
        "light": ("hub_light",),
        "button": ("turn_off_both",),
    }
    occupancy_switch = registry.async_get(hub.entity("switch", "follow_occupancy"))
    assert occupancy_switch.entity_category is None
    assert not occupancy_switch.disabled
    for platform, keys in keys_by_platform.items():
        for key in keys:
            entity_id = hub.entity(platform, key)
            # These are the actual config/entity_registry/list_for_display records.
            display = json.loads(registry.async_get(entity_id).display_json_repr)
            assert display["ei"] == entity_id
            assert display["pl"] == DOMAIN
            assert display["di"] == device.id
            assert display["tk"] == key


async def _set_sensor_swap(hass, hub, enabled):
    """Use the per-bed options form just as the HA frontend does."""
    flow = hass.config_entries.options
    result = await flow.async_init(hub.entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    field = next(
        k for k in result["data_schema"].schema if k == CONF_SWAP_SLEEP_SENSORS
    )
    assert field.default() is hub.entry.options.get(CONF_SWAP_SLEEP_SENSORS, False)
    result = await flow.async_configure(
        result["flow_id"], {CONF_SWAP_SLEEP_SENSORS: enabled}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


@pytest.mark.parametrize("active", ["sensor1", "sensor2"])
async def test_swap_sleep_sensors_live_and_revert(hass, hub, freezer, active):
    """Only the three sleep readings move, including on subsequent updates."""
    original = "left" if active == "sensor1" else "right"
    swapped = "right" if active == "sensor1" else "left"
    bed = hub.entry.runtime_data

    async def report(tick):
        hub.raw["sensors"] = {
            key: sensor(tick, 0 if key == active else 5)
            for key in ("sensor1", "sensor2")
        }
        hub.push()
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=1))

    def check(occupied, empty):
        assert hub.state("binary_sensor", f"{occupied}_occupancy").state == "on"
        assert hub.state("sensor", f"{occupied}_heart").state == "68"
        assert hub.state("sensor", f"{occupied}_breathing").state == "15"
        assert hub.state("binary_sensor", f"{empty}_occupancy").state == "off"
        assert hub.state("sensor", f"{empty}_heart").state == "unknown"
        assert hub.state("sensor", f"{empty}_breathing").state == "unknown"
        assert hub.state("sensor", "left_temperature").state == "21.5"
        assert hub.state("sensor", "right_temperature").state == "23.0"
        assert hub.state("climate", "left").state == "heat_cool"
        assert hub.state("climate", "right").state == "off"
        assert not hub.commands

    for tick in range(5):
        await report(tick)
    check(original, swapped)
    await _set_sensor_swap(hass, hub, True)
    assert hub.entry.runtime_data is bed
    check(swapped, original)
    await report(5)
    check(swapped, original)
    bed.offline()
    assert hub.state("binary_sensor", f"{swapped}_occupancy").state == STATE_UNAVAILABLE
    for tick in range(6, 11):
        await report(tick)
    check(swapped, original)
    await _set_sensor_swap(hass, hub, False)
    check(original, swapped)


async def test_sensor_swap_persists_and_follows_single_sensor_timeout(
    hass, hub, freezer
):
    await _set_sensor_swap(hass, hub, True)
    assert await hass.config_entries.async_reload(hub.entry.entry_id)
    for tick in range(6):
        hub.raw["sensors"] = {"sensor1": sensor(tick, 0), "sensor2": sensor(tick, 5)}
        hub.push()
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=1))
    assert hub.state("binary_sensor", "right_occupancy").state == "on"
    # Only sensor 2 advances. Sensor 1 must time out on its reassigned side.
    freezer.tick(timedelta(seconds=8))
    hub.raw["sensors"]["sensor2"] = sensor(14, 5)
    hub.push()
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=7))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hub.state("binary_sensor", "right_occupancy").state == STATE_UNAVAILABLE
    assert hub.state("sensor", "right_heart").state == STATE_UNAVAILABLE
    assert hub.state("binary_sensor", "left_occupancy").state == "off"
    assert hub.state("climate", "right").state == "off"
    assert not hub.commands


async def test_possible_echo_is_unknown_without_duplicate_vitals(
    hass, hub, freezer, snapshot
):
    """A sensor echo cannot claim a person is present or absent."""
    for tick in range(12):
        first = sensor(tick, 5 if tick < 2 else 0)
        other = sensor(tick, 5 if tick < 3 else 0)
        other[15:17] = [70, 16]
        hub.raw["sensors"] = {"sensor1": first, "sensor2": other}
        hub.push()
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=1))
    assert hub.state("binary_sensor", "left_occupancy").state == "on"
    assert hub.state("sensor", "left_heart").state == "68"
    suspect = hub.state("binary_sensor", "right_occupancy")
    assert suspect.state == "unknown"
    assert suspect.attributes["possible_echo"] is True
    assert suspect == snapshot(name="overlap")
    assert hub.state("sensor", "right_heart").state == "unknown"
    assert hub.state("sensor", "right_breathing").state == "unknown"
    await _set_sensor_swap(hass, hub, True)
    assert hub.state("binary_sensor", "right_occupancy").state == "on"
    assert (
        "possible_echo" not in hub.state("binary_sensor", "right_occupancy").attributes
    )
    assert hub.state("sensor", "right_heart").state == "68"
    assert hub.state("sensor", "left_heart").state == "unknown"
    suspect = hub.state("binary_sensor", "left_occupancy")
    assert suspect.state == "unknown"
    assert suspect.attributes["possible_echo"] is True
    hub.raw["sensors"] = {"sensor1": sensor(12, 0), "sensor2": sensor(12, 5)}
    hub.push()
    await hass.async_block_till_done()
    clear = hub.state("binary_sensor", "left_occupancy")
    assert clear.state == "off"
    assert "possible_echo" not in clear.attributes
    assert not hub.commands


@pytest.mark.parametrize("interruption", ["broker", "timeout", "reboot"])
async def test_overlap_recovery_requires_fresh_reports(
    hass, hub, freezer, interruption
):
    """An outage clears live readings. A hub reboot also clears arrival order."""
    bed = hub.entry.runtime_data
    await hub.call("switch", "follow_occupancy", "turn_on")

    async def report(tick):
        hub.raw["sensors"] = {
            "sensor1": sensor(tick, 5 if tick < 2 else 0),
            "sensor2": sensor(tick, 5 if tick < 8 else 0),
        }
        hub.raw["sensors"]["sensor2"][15:17] = [70, 16]
        hub.push()
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=1))

    for tick in range(16):
        await report(tick)
    assert bed.presence == "occupied"
    assert hub.state("binary_sensor", "right_occupancy").attributes["possible_echo"]
    if interruption == "broker":
        async_dispatcher_send(hass, mqtt.MQTT_CONNECTION_STATE, False)
        await hass.async_block_till_done()
    else:
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=14))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert bed.presence == "unknown"
    assert hub.state("binary_sensor", "left_occupancy").state == STATE_UNAVAILABLE
    assert hub.state("sensor", "right_heart").state == STATE_UNAVAILABLE
    if interruption == "broker":
        async_dispatcher_send(hass, mqtt.MQTT_CONNECTION_STATE, True)
        hub.push(retain=True)
        await hass.async_block_till_done()
        assert hub.state("binary_sensor", "left_occupancy").state == STATE_UNAVAILABLE
    elif interruption == "reboot":
        hub.raw["uptime_ms"] = 100
    await report(46)
    assert bed.presence == "unknown"
    for tick in range(47, 54):
        await report(tick)
    first = hub.state("binary_sensor", "left_occupancy")
    other = hub.state("binary_sensor", "right_occupancy")
    if interruption == "reboot":
        assert bed.presence == "unknown"
        assert first.state == "unknown"
        assert first.attributes["possible_echo"]
        assert hub.state("sensor", "left_heart").state == "unknown"
    else:
        assert bed.presence == "occupied"
        assert first.state == "on"
    assert other.state == "unknown"
    assert other.attributes["possible_echo"]
    assert hub.state("sensor", "right_heart").state == "unknown"
    assert hub.commands == ["SET RIGHT 24"]  # Only the original, confirmed arrival.


async def test_live_entities_and_diagnostics(hass, hub, freezer, snapshot):
    assert hub.state("climate", "left").state == STATE_UNAVAILABLE
    hub.push(retain=True)
    async_fire_mqtt_message(hass, OUT, "bad json")
    async_fire_mqtt_message(hass, OUT, json.dumps(dict(hub.raw, serial="OTHER")))
    assert hub.state("climate", "left").state == STATE_UNAVAILABLE
    hub.push()
    await hass.async_block_till_done()
    for platform, key in (
        ("climate", "left"),
        ("climate", "right"),
        ("sensor", "left_temperature"),
        ("sensor", "humidity"),
        ("sensor", "system"),
        ("light", "hub_light"),
        ("switch", "quiet_mode"),
    ):
        state = hub.state(platform, key)
        assert state == snapshot(name=state.entity_id)
    for key in ("fault", "safety_problem", "check_water"):
        assert hub.state("binary_sensor", key).state == "off"
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, SERIAL), hub.entry.entry_id
    )
    assert device.serial_number == SERIAL and device.sw_version == "2.6.3"
    assert hub.state("binary_sensor", "left_occupancy").state == STATE_UNAVAILABLE
    for tick in (1, 2, 3):
        freezer.tick(timedelta(seconds=1))
        for frame in hub.raw["sensors"].values():
            frame[11:15] = tick.to_bytes(4, "little")
        hub.push()
        await hass.async_block_till_done()
    assert hub.state("binary_sensor", "left_occupancy").state == "on"
    assert hub.state("binary_sensor", "right_occupancy").state == "off"
    for key in ("left_heart", "left_breathing", "right_heart", "right_breathing"):
        state = hub.state("sensor", key)
        assert state == snapshot(name=state.entity_id)
    assert not hub.commands
    assert await async_get_config_entry_diagnostics(hass, hub.entry) == {
        "connection": "shared",
        "online": True,
        "firmware": "2.6.3",
        "system": "SYSTEM_ON",
        "fault": False,
        "safety_ok": True,
        "check_water": False,
    }
    freezer.tick(timedelta(seconds=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hub.state("sensor", "left_heart").state == STATE_UNAVAILABLE
    assert hub.state("climate", "left").state == "heat_cool"
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hub.state("climate", "left").state == STATE_UNAVAILABLE
    hub.push()
    await hass.async_block_till_done()
    assert hub.state("climate", "left").state == "heat_cool"
    assert hub.state("sensor", "left_heart").state == STATE_UNAVAILABLE


async def test_only_curve_actions_are_registered(hass, hub):
    """Manual temperatures use the standard climate entities."""
    assert set(hass.services.async_services_for_domain(DOMAIN)) == {
        "save_curve",
        "hold_curve",
        "resume_curve",
    }


async def test_per_side_climate_and_whole_bed_shutoff(hass, hub, mqtt_mock):
    hub.raw["system_state"] = "SYSTEM_OFF"
    hub.raw["tec"]["left"]["control_enabled"] = False
    hub.push()
    await hass.async_block_till_done()
    await hub.call(
        "climate", "right", "set_temperature", temperature=25.125, hvac_mode="heat_cool"
    )
    assert hub.commands == ["SET RIGHT 25.12", "SYSTEM ON"]
    assert hub.state("climate", "right").attributes["temperature"] == 25.1
    await hub.call("climate", "left", "turn_off")
    await hub.call("climate", "left", "turn_on")
    assert hub.commands[-2:] == ["CLEAR LEFT", "SET LEFT 22"]
    assert hub.state("climate", "right").attributes["temperature"] == 25.1
    await hub.call("button", "turn_off_both", "press")
    assert hub.commands[-1] == "CLEAR BOTH"
    assert all(hub.state("climate", side).state == "off" for side in ("left", "right"))
    for call in mqtt_mock.async_publish.call_args_list:
        assert call.args[0] == IN and call.args[2:] == (1, False)


async def test_quiet_and_light(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    await hub.call("switch", "quiet_mode", "turn_on")
    assert hub.state("switch", "quiet_mode").state == "on"
    await hub.call("switch", "quiet_mode", "turn_off")
    await hub.call(
        "light", "hub_light", "turn_on", brightness=128, rgb_color=[10, 20, 240]
    )
    assert hub.state("light", "hub_light").attributes["rgb_color"] == (10, 20, 240)
    assert hub.state("light", "hub_light").attributes["brightness"] == 128
    await hub.call("light", "hub_light", "turn_off")
    assert hub.state("light", "hub_light").state == "off"
    await hub.call("light", "hub_light", "turn_on")
    assert hub.commands == [
        "FAN QUIET ON",
        "FAN QUIET OFF",
        "IB RGB 10 20 240",
        "IB DIMMER 50",
        "IB DIMMER 0",
        "IB DIMMER 100",
    ]


async def test_bad_targets_and_faults(hass, hub):
    hub.raw["tec"]["right"]["setpoint"] = 0
    hub.push()
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError):
        await hub.call("climate", "right", "turn_on")
    with pytest.raises(ServiceValidationError):
        await hub.call("climate", "left", "set_temperature", temperature=46)
    with pytest.raises(ServiceValidationError):
        await hub.call(
            "climate", "left", "set_temperature", temperature=21, hvac_mode="off"
        )
    hub.raw.update(safetyOk=False, errors={"FAN": 1}, water={"reservoir": 0})
    hub.push()
    await hass.async_block_till_done()
    for key in ("fault", "safety_problem", "check_water"):
        assert hub.state("binary_sensor", key).state == "on"
    with pytest.raises(HomeAssistantError):
        await hub.call("climate", "right", "set_temperature", temperature=21)
    await hub.call("climate", "left", "turn_off")
    assert hub.commands == ["CLEAR LEFT"]


async def test_confirmation_needs_a_fresh_frame(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    hub.auto_respond = False
    task = asyncio.create_task(hub.call("switch", "quiet_mode", "turn_off"))
    await asyncio.wait_for(hub.command_received.wait(), 2)
    hub.push(retain=True)
    await asyncio.sleep(0)
    assert not task.done()
    hub.push()
    await asyncio.wait_for(task, 2)
    with patch("custom_components.orion_sleep_local.coordinator.COMMAND_TIMEOUT", 0.02):
        with pytest.raises(HomeAssistantError) as error:
            await hub.call(
                "light", "hub_light", "turn_on", brightness=200, rgb_color=[20, 10, 5]
            )
        assert error.value.translation_key == "unconfirmed"
    assert hub.commands == ["FAN QUIET OFF", "IB RGB 20 10 5"]
    assert hub.state("light", "hub_light").attributes["brightness"] == 51


async def test_broker_reconnect_waits_for_fresh_status_then_finishes_queue(hass, hub):
    hub.push()
    await hass.async_block_till_done()
    bed = hub.entry.runtime_data
    hub.auto_respond = False
    first = asyncio.create_task(bed.set_target("left", 21))
    await asyncio.wait_for(hub.command_received.wait(), 2)
    second = asyncio.create_task(bed.set_quiet(True))
    await asyncio.sleep(0)
    async_dispatcher_send(hass, mqtt.MQTT_CONNECTION_STATE, False)
    await asyncio.sleep(0)
    assert hub.state("climate", "left").state == STATE_UNAVAILABLE
    async_dispatcher_send(hass, mqtt.MQTT_CONNECTION_STATE, True)
    hub.push(retain=True)
    await asyncio.sleep(0)
    assert not first.done() and not second.done()
    assert hub.commands == ["SET LEFT 21"]
    hub.auto_respond = True
    hub.push()
    await asyncio.wait_for(asyncio.gather(first, second), 2)
    assert sorted(hub.commands[1:]) == ["FAN QUIET ON", "SET LEFT 21"]
    assert hub.state("climate", "left").attributes["temperature"] == 21


@pytest.mark.parametrize("reason", ["restart", "unload"])
async def test_interrupt_pending_and_queued_commands(hass, hub, reason):
    hub.auto_respond = False
    hub.push()
    await hass.async_block_till_done()
    bed = hub.entry.runtime_data
    first = asyncio.create_task(bed.set_target("left", 21))
    await asyncio.wait_for(hub.command_received.wait(), 2)
    second = asyncio.create_task(bed.set_quiet(True))
    await asyncio.sleep(0)
    if reason == "restart":
        hub.raw["uptime_ms"] = 100
        hub.push()
    else:
        assert await hass.config_entries.async_unload(hub.entry.entry_id)
    results = await asyncio.wait_for(
        asyncio.gather(first, second, return_exceptions=True), 2
    )
    assert all(
        isinstance(e, HomeAssistantError) and e.translation_key == "offline"
        for e in results
    )
    assert hub.commands == ["SET LEFT 21"]


@pytest.mark.parametrize(
    ("units", "start", "command"),
    [(METRIC_SYSTEM, 20, "SET LEFT 21"), (US_CUSTOMARY_SYSTEM, 68, "SET LEFT 20.56")],
)
async def test_climate_increments_in_display_degrees(hass, hub, units, start, command):
    hass.config.units = units
    hub.raw["tec"]["left"]["setpoint"] = 20
    hub.push()
    await hass.async_block_till_done()
    for side in ("left", "right"):
        assert hub.state("climate", side).attributes["target_temp_step"] == 1
    attrs = hub.state("climate", "left").attributes
    assert attrs["temperature"] == start
    await hub.call(
        "climate",
        "left",
        "set_temperature",
        temperature=attrs["temperature"] + attrs["target_temp_step"],
    )
    assert hub.commands == [command]
    assert hub.state("climate", "left").attributes["temperature"] == start + 1


async def test_fahrenheit_service(hass, hub):
    hass.config.units = US_CUSTOMARY_SYSTEM
    hub.push()
    await hass.async_block_till_done()
    await hub.call("climate", "left", "set_temperature", temperature=70.5)
    assert hub.commands == ["SET LEFT 21.39"]


async def test_intervening_change_prevents_start(hass, hub):
    """The target is accepted, then cleared, before the broker returns."""
    hub.raw["system_state"] = "SYSTEM_OFF"
    hub.push()
    await hass.async_block_till_done()
    bed = hub.entry.runtime_data

    async def publish(command, *, qos):
        assert qos == 1
        hub.commands.append(command)
        hub.raw["tec"]["left"]["setpoint"] = 21
        hub.push()
        hub.raw["tec"]["left"]["control_enabled"] = False
        hub.push()
        await asyncio.sleep(0)

    with (
        patch.object(bed.broker, "publish", publish),
        pytest.raises(HomeAssistantError) as error,
    ):
        await bed.set_target("left", 21)
    assert error.value.translation_key == "state_changed"
    assert hub.commands == ["SET LEFT 21"]


async def test_simultaneous_bedtime_targets_must_match_together(hass, hub):
    hub.auto_respond = False
    hub.push()
    await hass.async_block_till_done()
    bed = hub.entry.runtime_data
    task = asyncio.create_task(
        bed.start_curve_sides(lambda: {"right": 24, "left": 20}, lambda: True)
    )
    await asyncio.wait_for(hub.command_received.wait(), 2)
    hub.raw["tec"]["left"]["setpoint"] = 20
    hub.push()
    await asyncio.sleep(0)
    assert not task.done()
    hub.raw["tec"]["right"]["control_enabled"] = True
    hub.push()
    await asyncio.wait_for(task, 2)
    assert hub.commands == ["SET BOTH 20 24"]


async def test_no_start_if_telemetry_incomplete(hass, hub):
    bed = hub.entry.runtime_data
    with pytest.raises(HomeAssistantError) as error:
        await bed.set_target("left", 20)
    assert error.value.translation_key == "offline"
    for missing in ("control_enabled", "system_state"):
        original = hub.raw if missing == "system_state" else hub.raw["tec"]["left"]
        value = original.pop(missing)
        hub.push()
        await hass.async_block_till_done()
        with pytest.raises(HomeAssistantError) as error:
            await bed.set_target("left", 20)
        assert error.value.translation_key == "hub_not_ready"
        original[missing] = value
    assert not hub.commands
