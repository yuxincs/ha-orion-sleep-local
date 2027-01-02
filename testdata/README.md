# Orion replay data

These fixtures use invented identifiers, readings and sensor clocks. The report cadence, repeated clocks, idle frames, delayed signals and silent intervals are modeled on patterns seen in local MQTT recordings. The recordings stay private. Tests run from a clean checkout with Home Assistant's test plugin and optionally a temporary loopback Mosquitto broker.

[status.json](status.json) is the starting MQTT payload for both transports. Each test gets a fresh copy. The simulator changes the fields it needs and publishes through MQTT. [schedule.json](schedule.json) is the input to Home Assistant's `orion_sleep_local.save_curve` action.

| Scenario | Behavior to check |
| --- | --- |
| [Solo reconnect](occupancy/solo_reconnect.json) | The second pad picks up one sleeper. After 30 seconds of silence, new readings confirm the overlap again. |
| [Brief clear](occupancy/brief_clear.json) | One pad briefly reports clear during overlap. Its return keeps the same side running and never starts the other side. |
| [Simultaneous pickup](occupancy/simultaneous_pickup.json) | Both pads detect together. A momentary clear cannot decide the side. Only a sustained single signal can start its zone. |
| [Cold overlap](occupancy/cold_overlap.json) | Home Assistant starts with both pads active. Noisy readings settle, then separate. Neither zone starts without a fresh arrival. |
| [Late pickup](occupancy/late_pickup.json) | After two minutes with one sleeper, the other pad reports movement, then matching rates. It must never start the empty side. |
| [Stalled arrival](occupancy/stalled_arrival.json) | The leading clock stalls briefly. The other pad takes over 90 seconds to produce rates, then settles. Only the leading pad can start a zone. |
| [Delayed pickup](occupancy/delayed_pickup.json) | The other pad responds about 16 seconds later. A brief second signal also appears much later during movement. |
| [Noisy return](occupancy/noisy_return.json) | The pads initially disagree after a gap, then track together again. The first pad to reconnect can be the one picking up an echo. |
| [Second sleeper](occupancy/second_sleeper.json) | Signals diverge without either pad first clearing. Both sleepers remain detectable after a gap. The schedule replay also checks that Daytime waits for the last departure. |
| [Sensor liveness](occupancy/sensor_liveness.json) | One sensor loses a rate, freezes, recovers and sends idle frames while the other keeps advancing. |
| [Power cycle](power_cycle.json) | A sleeper starts one side with a saved target. The other side starts while the first side's countdown continues. Each side turns off independently. |

## False double occupancy

[false_double_occupancy.json](false_double_occupancy.json) preserves the order of comparisons between two active pads during confirmed one-person and two-person periods. Each row represents a minute. Each character represents one pair of fresh sensor readings after both clocks advanced. Repeats and idle packets are omitted.

- `C` means the rates were close, within 4 beats/min and 3 breaths/min.
- `D` means the rates differed by more than 10 beats/min or 4 breaths/min.
- `I` means the differences fell between those thresholds.
- `?` means at least one rate was missing.

The file contains no measured rates, device identifiers, raw messages or timestamps. The [simulator](../tests/orion_frames.py) assigns synthetic readings to the four categories and spaces the comparisons evenly within each minute.

The [regression tests](../tests/test_replay.py) start with no known arrival order at one-minute intervals and replay three minutes at a time. All 79 overlapping solo windows must stay ambiguous. All seven two-person windows must confirm both sleepers. The solo window with the longest initial run of distinct readings also runs through Home Assistant to check entity states and verify that neither zone starts.

## Adding a replay

Add a JSON array under `occupancy/` for a scenario that begins with both zones disabled and **Follow occupancy** on. The [replay test](../tests/test_replay.py) discovers these files automatically. Add its expected commands to the test, using an empty list for a scenario with no power changes.

```json
[
  {"ticks": 3, "sensor1": [0, 0, 5], "sensor2": [0, 0, 5]},
  {"ticks": 6, "sensor1": [67, 15, 0], "sensor2": [0, 0, 5]},
  {"silence_s": 30},
  {"ticks": 1, "sensor1": "idle", "sensor2": [0, 0, 5]}
]
```

- A tick produces two QoS 0 reports 530 ms apart. Both carry the same four-byte sensor clock. Home Assistant's test clock advances without waiting in real time.
- Each triple holds heart rate, breathing rate and [status code](../docs/protocol.md#sleep-readings) in wire order, bytes 15–17. Use 0 or 255 for a missing rate.
- `"idle"` sends an empty sensor block. `"frozen"` repeats that pad's previous block, including its clock. `silence_s` pauses both reports while Home Assistant timers continue to run.
- Keep expected outcomes in [snapshots](../tests/snapshots/) and test assertions. Review changes to the timing, overlap flags, occupancy, power and commands before accepting a new baseline. See [how to run and update snapshots](../docs/development.md#replays-and-snapshots).

Use only synthetic values here. Raw messages can contain sleep readings, network details, serial numbers and timestamps.
