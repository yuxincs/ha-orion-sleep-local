"""Orion Sleep Local constants."""

DOMAIN = "orion_sleep_local"
CONF_SERIAL = "serial"
CONF_SWAP_SLEEP_SENSORS = "swap_sleep_sensors"
CONF_FOLLOW_OCCUPANCY = "follow_occupancy"
CONF_AUTO_OFF_DELAY = "auto_off_delay"
DEFAULT_AUTO_OFF_DELAY = 30
DEFAULT_PORT = 1884
DISCOVERY_TOPIC = "orion/+/out"
SIDES = ("left", "right")
MIN_TEMP_C = 10
MAX_TEMP_C = 45
STATUS_TIMEOUT = 20
SENSOR_TIMEOUT = 15
OCCUPANCY_DELAY = 3
PUBLISH_TIMEOUT = 5
COMMAND_TIMEOUT = 15
