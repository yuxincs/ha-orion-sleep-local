# Orion Sleep local MQTT protocol notes

Orion publishes an [HTTPS API](https://docs.orionsleep.com/api) and an [API and MCP documentation index](https://docs.orionsleep.com/llms.txt). I found no manufacturer specification for local MQTT. The wire details below combine public community documentation, a read-only check on one hub, and the behavior implemented here.

## Evidence

| Source | What it establishes |
| --- | --- |
| Local observation on 2.6.3 | A hub connected to a plaintext MQTT listener on 1883 after a local DNS override. Six consecutive JSON reports had matching serials and arrived about 0.53 seconds apart. The parser recognized the two zones, sensor arrays, hub state, lighting, fan mode, humidity, water, firmware, uptime, faults and signal fields. |
| [Community command notes](https://www.reddit.com/r/Orion_Sleep/comments/1va4pe0/comment/p1kxqeu/) and [sensor layout](https://www.reddit.com/r/Orion_Sleep/comments/1va4pe0/comment/phz4axj/) | Topic names, command syntax and sleep-array offsets. Some listed operations are unverified. |
| [tdickman’s hardware test](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/live-test-report.md) and [sensor investigation](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/sensor-investigation.md) | Observed command responses and limitations on 2.6.2. The temperature test used 19 and 19.5 °C. |
| [Ember & Tide cutover](https://github.com/ncbudd/ember-tide/blob/main/docs/bed-cutover.md) and [local driver](https://github.com/ncbudd/ember-tide/blob/main/core/embertide/drivers/orion_mqtt.py) | Broker separation, idle frames, sensor cross-talk and malformed JSON handling. |

The test suite exercises commands in simulation. A separate local session on 2.6.3 confirmed a right-side target and startup from live hub reports. This does not verify every command or the connection to Orion’s servers. No personal frames are included here.

## Messages

| Topic | Sender | Payload |
| --- | --- | --- |
| `orion/<serial>/out` | Hub | JSON status report |
| `orion/<serial>/historical/left`, `orion/<serial>/historical/right` | Hub | Per-side binary messages. The observed idle payload was `00 01 00` on both topics, QoS 0 with retain disabled. |
| `orion/<serial>/in` | Home Assistant | One UTF-8 command, retain disabled. Initial manual requests use QoS 1. Scheduled changes, occupancy changes and recovery attempts use QoS 0. |

Discovery listens to `orion/+/out` unless a serial is given. Runtime subscriptions name one bed. A report must have `type = status`, a matching serial in the topic and body, and a recognized zone, temperature or sensor field. Short online announcements and retained messages do not establish availability.

The parser limits input to 64 KiB. If decoding fails, it handles bare `nan` or `inf` values and broken sensor version strings observed on earlier firmware. It ignores other unparseable reports.

### Per-side history messages

Two local recordings on firmware 2.6.3 showed the hub publishing a left/right pair roughly every 30.34 seconds while both sensors reported clear or idle. Consecutive pairs were exactly 57 live reports apart within each recording. The timing continued across a broker restart. The first ten accepted pairs all carried the same three bytes.

The first observed pair arrived 30.7 seconds after hub boot. In the next live report, `sensors.sensor1LastHistoricalStatusLength` and `sensors.sensor2LastHistoricalStatusLength` changed from 0 to 5. That length differs from the three-byte MQTT payload size. Both sensors reported 0 for historical status and current duration throughout. An empty-history marker is plausible. The byte layout and behavior during a sleep session remain unverified.

These are application messages. [MQTT 3.1.1 sections 3.12 and 4.3.1](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html) specify that PINGREQ has no payload and QoS 0 PUBLISH requires no acknowledgment. The broker denied four pairs during the first recording. The hub sent another live report within 0.55 seconds of each denial on the same connection. The integration ignores both history topics for availability and sensor state.

### Status fields

| Field | Interpretation |
| --- | --- |
| `tec.left`, `tec.right` | `control_enabled` and `setpoint` in °C. Mode numbers are left uninterpreted. |
| `temps.ib_left`, `temps.ib_right` | Measured pad temperature. Boot-time zeros are unavailable. |
| `system_state`, `uptime_ms`, `fw.version` | Reported hub state, restart detection and device firmware. |
| `fans.quiet_mode` | Quiet mode flag. |
| `led.idle_r`, `idle_g`, `idle_b`, `led_brightness` | Requested RGB channels, 0–255, and separate dimmer percentage. |
| `ambient.humidity_filtered`, `wifi.rssi` | Relative humidity and Wi-Fi signal strength in dBm. |
| `errors`, `ptc_ok`, `ltec_ok`, `rtec_ok`, `safetyOk` | Hub-reported fault and safety indications. |
| `water.reservoir`, `ctank_left`, `ctank_right` | A numeric switch value other than 1 prompts a water check. The meaning of individual abnormal values is uncertain. |
| `sensors.sensor1`, `sensors.sensor2` | Two sleep sensor byte arrays. The [side assignment](#side-mapping) is configurable per bed. |

### Bedding animation

The hub reports the target, measured temperature and whether each side is enabled. Numeric TEC modes have no verified mapping to active heating or cooling. For example, [a firmware 2.6.2 report](https://github.com/ncbudd/ember-tide/blob/33421e1201e739fa88331772236637142ded0411/core/tests/fixtures/orion_fw262_frames.json#L5) shows mode `2` with both sides off. The integration leaves Home Assistant’s `hvac_action` unset.

The card estimates demand only when the hub reports `SYSTEM_ON`, that side is enabled and no hub or safety fault is active. A confirmed target at least 0.5 °C above the measured pad temperature gives a warm wave. A target that far below gives a cool wave. With whole-degree Fahrenheit readings, the first visible difference is 1 °F. A draft temperature or pending command cannot change the direction. The wave stops near the target and when readings become unavailable.

If a climate entity supplies `hvac_action`, only explicit `heating` or `cooling` animates its side. The effect runs locally in the browser without polling or issuing commands.

### Sleep readings

All offsets are zero-based. Byte 3 equal to `0x13` marks a live report. Zero marks an idle block. Bytes 11–14 form an opaque clock, 15 is heart rate, 16 is breathing rate, and 17 is the status. Both 0 and 255 are invalid rate readings.

| Status | Treatment |
| --- | --- |
| 0, 4, 6, 7 | Occupancy candidate, including movement |
| 2 | Occupancy candidate, breathing rate unknown |
| 3 | Occupancy candidate, heart rate unknown |
| 5 | Clear immediately |
| 1, 255, other codes | Unknown, reset detection |

The integration requires a clock change after startup and three seconds of sustained occupancy before showing presence and vitals. Interleaved idle blocks hold the preceding report for up to ten seconds. An unchanged clock expires after 15 seconds even if MQTT reports keep arriving.

#### Side mapping

The [dashboard](controls.md#left-and-right) draws the bed from the foot facing the pillows. Each pillow uses the Home Assistant sleep entities with the same side name, including for history links. The [community mapping](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant#left-and-right-presence) assigns `sensor1` to Left and `sensor2` to Right by default. Climate zones follow [Orion’s sleeper perspective](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant#entities-per-bed).

| Pillow and HA sleep side | Default sensor | With **Swap sleep sensors** | Hub climate zone | Temperature | Saved name |
| --- | --- | --- | --- | --- | --- |
| Left | `sensor1` | `sensor2` | `right` | `temps.ib_right` | `right_name` |
| Right | `sensor2` | `sensor1` | `left` | `temps.ib_left` | `left_name` |

**Swap sleep sensors** in the integration changes which sensor feeds each Home Assistant entity. The integration applies the swap after freshness and overlap checks. Occupancy, heart rate, breathing rate, availability and the overlap flag move together. Entity IDs stay the same and recorded history stays with its original entity.

#### One sleeper, two signals

[Community testing](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/sensor-investigation.md) found that a single sleeper can generate valid reports on both pads. [Ember & Tide](https://github.com/ncbudd/ember-tide/blob/ddd5190e6f64675e16361a5d629ae3e0ec0d4936/core/embertide/engine/presence.py#L427-L463) documented a case where the second pad activated 15 seconds later.

In one local replay, the second pad reported occupancy about a second after the first. Neither side had usable rates when the ordinary three-second confirmation finished. The signals later agreed intermittently. The filter showed one occupied side during the solo interval and recognized both after a second person joined, even though the second pad never reported empty between those events. The first signal alone cannot identify which half the sleeper was on. Avoid using an overlap event to calibrate the sides.

The following thresholds are local heuristics. Heating, cooling and user-assigned names play no part in detection.

1. **Arrival order.** Every new period with both pads active gets checked, even hours after the first arrival. An already confirmed sleeper or an earlier transition from clear takes priority. A brief clear on that side preserves the order while the other signal remains ambiguous. If both appear together, the filter has no reason to prefer either side.
2. **Comparisons.** Both sensor clocks must advance and both rates must be present. A match means differences of at most 4 beats/min and 3 breaths/min. Clear separation means a difference of more than 10 beats/min or 4 breaths/min. The filter keeps up to 360 timestamps and comparison flags in memory for at most three minutes. It stores no rate history.
3. **Initial confirmation.** During a live arrival, two or more consistently separate pairs allow normal three-second confirmation. If Home Assistant starts with both pads active, it waits for sustained evidence. During the first 90 seconds, a noisy start can be corrected when 80% of pairs in the last 30 seconds match, with at least 12 pairs spanning 10 seconds.
4. **Separation.** The filter accepts 90% clear separation over a minute. For an ordered new arrival with no matches, it can use a shorter 20-second window. After 90 seconds, fewer than three matches can resolve an ordered arrival. With no order, this requires zero matches and at least half the pairs clearly separate. After three minutes, fewer than 10% matches can resolve either case. These checks need at least 12 pairs spanning three quarters of the relevant window and a recent comparison. Missing rates alone never confirm a second person.
5. **Interruptions.** Live readings clear on expiry or disconnect. For up to 60 seconds from the last paired activity, the filter remembers an established order with at least three matches, or that both sleepers were confirmed. The first snapshot on return provides a baseline. Two previously confirmed sleepers can recover with three or more fresh, clearly separate pairs spanning at least three seconds in the last five. A clear or invalid report on return, a detected hub reboot or an integration restart discards the prior order.

During suspected overlap, Home Assistant marks the uncertain side `unknown` with `possible_echo: true` and hides its rates. This applies to both sides if the order is unknown. **Bed details** shows **Signal overlap**. Each withheld side must pass normal confirmation again. **Follow occupancy** requires a live arrival from clear, so a restart with both pads active cannot start either zone. A sleeper can still be detected twice, and two people with similar signals can be mistaken for one. Avoid using these readings to count people.

## Implemented commands

| Operation | Command | Evidence required in a fresh report |
| --- | --- | --- |
| Set one side | `SET LEFT <°C>` or `SET RIGHT <°C>` | Side enabled, target matches |
| Simultaneous scheduled start | `SET BOTH <left °C> <right °C>` | Both enabled and both targets match together |
| Start after a confirmed target | `SYSTEM ON` | Hub reports `PENDING_ON` or `SYSTEM_ON` with matching target |
| Disable control | `CLEAR LEFT`, `CLEAR RIGHT` or `CLEAR BOTH` | Named controls disabled |
| Quiet mode | `FAN QUIET ON` or `FAN QUIET OFF` | Quiet mode matches |
| Color | `IB RGB <r> <g> <b>` | Requested idle RGB matches |
| Brightness | `IB DIMMER <percent>` | Percentage matches |

The schedule stores whole degrees in the chosen unit. The integration converts targets to Celsius for MQTT, rounds to two decimal places and checks the [published Celsius range](https://docs.orionsleep.com/api/devices). The integration sends `SYSTEM ON` only when a new target has been confirmed and the system is still off. Pending startup means the request was accepted. Heating or cooling may take longer.

A temperature-only edit on an off side writes its next target to the config entry’s `next_start_temperatures_c` option. The integration sends no MQTT command for that edit. Manual and occupancy starts use the saved value in the initial `SET`. Once a live report shows the side enabled with a valid target and shared power `PENDING_ON` or `SYSTEM_ON`, the integration discards that side’s saved value. A confirmed `SET` while shared power is off is insufficient.

The climate entity exposes `target_status` as `reported`, `saved`, `pending` or `failed`. A pending request also exposes `pending_temperature_c` for display during startup. These request details stay in memory. The climate entity’s `temperature` on a running side always comes from the hub. A late matching report can clear a confirmation error without resending the command.

At bedtime, a schedule can start an off side when the latest report confirms normal fault, safety and water readings. Two simultaneous starts use `SET BOTH`. Before sending `SYSTEM ON`, the integration checks that every unrequested side is disabled and that the bedtime is still valid. Bedtime is the only scheduled point that can start a side.

With **Schedule** on, a manual temperature change starts a [timed hold](temperature-curve.md#temporary-changes) by default. Switching duration sends no MQTT command. Resuming restores the scheduled target. On an off side, resuming or reaching a point after the Daytime deadline only updates `next_start_temperatures_c`. **Until I cancel** skips scheduled temperatures, including custom points, and keeps the latest manual target for Bedtime.

At [Daytime](temperature-curve.md#daytime), the integration sends `CLEAR LEFT` or `CLEAR RIGHT` with QoS 0 as soon as both pads report empty after Wake-up or the local deadline arrives. If that side’s **Follow occupancy** countdown finishes first, its shutoff also completes the pending Daytime point. A fresh report with that side disabled saves its Daytime temperature in `next_start_temperatures_c`, or the held temperature for **Until I cancel**. A failed or canceled shutoff leaves the live target in place. An early Daytime ends a timed hold and skips the remaining morning points.

With [Follow occupancy](../README.md#follow-occupancy) enabled, each pad controls the [zone under its pillow](#side-mapping). A confirmed arrival after a clear reading sends `SET RIGHT` for Home Assistant’s **Left occupancy** or `SET LEFT` for **Right occupancy** if that zone is off. The integration uses that zone’s saved temperature or live `tec` setpoint, followed by `SYSTEM ON` if needed. It rechecks occupancy at the front of the queue and before starting shared power. A departure sends `CLEAR` for the same zone only after its pad stays clear for the configured delay. No extra MQTT subscriptions or polling are needed.

In one local recording, all five individual `CLEAR LEFT` or `CLEAR RIGHT` operations left the corresponding setpoint unchanged while disabled. A [community hardware test](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant/blob/main/docs/live-test-report.md) found that rebooting the hub could reset both targets. Occupancy startup requires a valid reported target for the requested zone. If the hub is off, starting it also requires confirmation that the other zone is disabled.

### Command recovery

Requests for one bed run in sequence. Each publish has a five-second timeout followed by up to 15 seconds for a matching report. A publish failure, broker disconnect or a break of at least five seconds in the report stream can leave a request pending. A healthy stream of nonmatching reports still produces a confirmation error.

The integration waits for a fresh, non-retained report from the same bed before retrying. A waiting request releases the command lock. The queue lives in memory, permits up to three attempts per request and expires requests after 60 seconds. A minute without a valid report also clears the queue. Recovery attempts use QoS 0 and never retain the command.

- A matching report completes the step. For example, an accepted `SET` can be followed by `SYSTEM ON` without repeating the temperature change.
- Newer manual requests supersede pending ones for the same controls. Recovery rechecks power, current targets, fault, water and safety readings before enabling a side. The schedule must still authorize the change.
- A hub reboot, integration unload or Home Assistant shutdown clears the command queue. Occupancy-based power needs a new transition after a disconnect. A retained report or a broker connection alone cannot activate a pending request.

### Schedule recovery

[Schedule recovery](temperature-curve.md#after-a-restart) uses Home Assistant’s [config entry options](https://contributors.home-assistant.io/core/integrations/config-entries/#change-a-config-entry). Each side saves its enabled and paused state, time zone and the night of a completed Daytime shutoff. Home Assistant stores **Until I cancel** separately from the UTC deadlines for timed holds, manual shutoffs and pending Daytime changes. For schedules with points after Wake-up, Home Assistant records the confirmed morning target on a hold or clean shutdown. On restart, it can distinguish a missed change from a manual override. An enabled schedule also saves the hub’s last known uptime when the settings change or the integration shuts down cleanly. Normal status reports and intermediate steps in older Gradual schedules cause no storage writes.

A fresh status with complete safety readings must arrive before timers are armed. If a saved uptime is available, the integration waits for a live uptime to compare. A lower value indicates a hub reboot and pauses the schedules. Uptime alone cannot identify every reboot during an outage. Changing the time zone also requires a manual Resume.
