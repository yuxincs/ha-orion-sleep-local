# Orion Sleep Local

[![CI](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml/badge.svg)](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml) · [Latest release](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest) · [Download offline preview](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest/download/orion-sleep-preview.html)

Control an Orion Sleep topper from Home Assistant through a local MQTT broker. No Orion account, API key, or Ember & Tide installation is needed. This is an unofficial integration for **Home Assistant Core 2026.10 or later**.

**Switching the hub to local MQTT disconnects the Orion app.** Plan to manage temperatures and schedules in Home Assistant while the DNS override is active. To switch back, remove the override, undo any internet block for the hub, and power-cycle it. Check the temperatures afterward.

| Per side | Shared by the bed |
| --- | --- |
| Climate control with target, measured temperature, and on/off | [Follow occupancy](#follow-occupancy), quiet mode, RGB hub light, and brightness |
| Pad temperature, occupancy, heart rate, and breathing rate | Room humidity, hub state, firmware, and optional Wi-Fi signal |
| Nightly temperature curve, manual holds and skips | Fault, safety, and water checks plus a button to turn off both sides |

Live telemetry was checked on **firmware 2.6.3**. All commands in this project were tested against a **simulated hub**. See the [protocol notes](docs/protocol.md) for field mappings, command evidence, and limits.

<img src="docs/orion-sleep-card.png" width="390" alt="Orion Sleep card with independent temperature controls for each side. Tap a large temperature to toggle that side.">

The [dashboard card](#3-add-the-dashboard-card) is included. To try it offline, open the downloaded `orion-sleep-preview.html` in a browser or open [examples/card.html](examples/card.html) from a local copy of this repository. The preview uses simulated data and sends no commands to Home Assistant or the bed.

Tap **Set curve** or the small graph under either side to edit its [overnight temperature curve](docs/temperature-curve.md). In the demo, **Next change** advances the simulated clock. On a real installation the curve runs in Home Assistant with the dashboard closed.

## 1. Connect the bed

The bed uses plaintext MQTT on TCP **1883**. Reports can contain sleep readings, the device serial number, and Wi-Fi details. Restrict this listener to the bed’s reserved address and keep it off the public internet. Use a separate authenticated listener for Home Assistant. The [Mosquitto example](examples/mosquitto/README.md) includes both listeners and their topic permissions.

1. Reserve LAN addresses for the broker and the Orion hub. If you already have an authenticated MQTT server on 1883, use another IP or host for the bed broker. Keep your existing access controls in place.
2. Start the broker. The bed publishes live status to `orion/+/out` and receives commands on `orion/+/in`. Home Assistant needs the reverse permissions. The [bed topic rules](examples/mosquitto/bed.acl) also allow the hub to publish left and right history. Home Assistant only uses live status.
3. On the DNS resolver used by the bed, override **only** `dev.orionbed.com` with the broker’s LAN address. Verify the A record from the bed’s network. Check any other DNS servers supplied to that network as well.
4. Unplug the hub for ten seconds, then reconnect it. Look for fresh `orion/<serial>/out` messages within a minute. A power cycle may clear enabled zones or change their targets.

The [Ember & Tide cutover guide](https://github.com/ncbudd/ember-tide/blob/main/docs/bed-cutover.md) has instructions for several router and DNS products. This integration uses the bed’s own topics directly.

### Optional read-only test on macOS

With Homebrew Mosquitto installed, run the following from this repository, substituting the Mac’s LAN IP.

```sh
zsh scripts/mqtt-monitor.zsh 192.168.1.20
```

The monitor uses a private Unix socket. With Python 3.9 or later, it shows the first status for each bed immediately and groups repeated reports every 30 seconds. Use `zsh scripts/mqtt-monitor.zsh --raw 192.168.1.20` to print every payload. Any client that reaches the TCP listener can publish. Keep the terminal output private. **Stop the monitor with Ctrl-C before starting the regular broker on the same IP and port.** Its temporary listener cannot deliver commands to the hub or supply reports to Home Assistant over TCP.

## 2. Install and configure

1. Install the integration and its bundled card using either method.
   - **HACS** — Under **Custom repositories**, add `https://github.com/yuxincs/ha-orion-sleep-local` as an **Integration**, then find and download **Orion Sleep Local**.
   - **Manual** — Download `orion_sleep_local-<version>.zip` from the [latest release](https://github.com/yuxincs/ha-orion-sleep-local/releases/latest) and extract it into `/config`. Check that `/config/custom_components/orion_sleep_local/manifest.json` exists.
2. Restart Home Assistant. Open **Settings → Devices & services → Add integration → Orion Sleep Local**.
3. Choose the connection that can read the bed’s status.

   | Option | When to use it |
   | --- | --- |
   | **Connect to a separate broker** | Use the broker’s local hostname or IP and the app listener, port **1884** in the example. Enter its credentials. Enable TLS only for a TLS listener with a trusted certificate matching the host. |
   | **Use Home Assistant’s MQTT connection** | Use this if the existing MQTT integration already has access to the Orion topics, directly or through a broker bridge. |

   Without an existing MQTT integration, the separate broker form opens directly. Use the broker’s own address in this form. The hostname `dev.orionbed.com` belongs in the bed’s DNS override.
4. Leave the serial blank to listen for four seconds and pick a reporting bed. If your broker restricts wildcard subscriptions, enter the exact serial from the topic. Setup requires fresh matching telemetry and sends no commands.
5. Add each additional bed separately. **Reconfigure** keeps the serial number and entity identities when you change brokers. Enter the password again if required.

### Follow occupancy

Open **Bed settings** (the gear on the card) or **Controls** on the bed’s Home Assistant device page. Both show the same **Follow occupancy** switch. It starts off, remembers your choice across restarts and works with the dashboard closed. Flipping the switch leaves the current power settings alone.

<img src="docs/bed-settings.png" width="348" alt="Bed settings with Follow occupancy, Quiet mode, Hub light and Turn off both sides">

To control it from a Home Assistant automation, target the bed’s **Follow occupancy** entity with `switch.turn_on`, `switch.turn_off` or `switch.toggle`.

- **First arrival** starts both sides after about three seconds of confirmed occupancy. Each side uses its own target reported by the hub. If either side is already on, the integration leaves both sides as they are.
- **Last departure** starts a **30-second** countdown. Both sides turn off together if both sensors stay clear. A return on either side or switching off **Follow occupancy** cancels the countdown.

To change the delay, open **Settings → Devices & services → Orion Sleep Local → Configure** and set **Shutoff delay** in seconds.

**Temperature curves take priority.** A scheduled side still starts at bedtime in an empty bed. If everyone leaves during a curve, the countdown waits for the last active curve to reach wake-up. An empty bed preheating before anyone gets in has no departure to trigger shutoff.

Manual power and target changes cancel a pending shutoff. Turning the bed off manually keeps it off while someone remains in bed, subject to the next [scheduled bedtime](docs/temperature-curve.md#how-timing-works). Occupancy controls require a new occupancy change after setup or a disconnect. Unknown or unavailable readings never count as an empty bed. Check that your occupancy readings are reliable before enabling automatic power.

## 3. Add the dashboard card

After adding the integration, refresh your browser or reopen the Home Assistant app. Edit a dashboard, choose **Add card → By card**, search for **Orion Sleep**, and save. The integration registers the card automatically. No separate resource or HACS frontend installation is required.

The editor lets you choose a bed, set a title, name each side, and hide heart and breathing rates. With multiple beds, select one per card. Renaming an entity in Home Assistant won’t break the card.

**Stand at the foot of the bed facing the pillows.** The card and its curve editor match what you see. Orion [names the sides from the sleeper’s perspective](https://github.com/tdickman/orion-sleep-local-mqtt-home-assistant#entities-per-bed). By default, each pillow follows its temperature zone. Home Assistant entities, YAML keys and automation targets keep Orion’s convention.

| Card position | Orion and HA entity | Card YAML | Example |
| --- | --- | --- | --- |
| Left | Right | `right_name` | Sam |
| Right | Left | `left_name` | Alex |

**Wrong pillow occupied?** Check with one side occupied and the other empty. Wait for any **Signal overlap** to clear.

- **Home Assistant is correct, but the card is reversed.** Edit the card and enable **Match pillows to Home Assistant sides** (`match_sleep_entities: true`). The left pillow now shows HA Left and the right pillow shows HA Right. Occupancy, heart rate, breathing rate and their history links move together on this card. Home Assistant entities and automations stay unchanged.
- **The Home Assistant entities themselves are reversed.** Open **Settings → Devices & services → Orion Sleep Local → Configure** for that bed and change **Swap sleep sensors**. This changes the readings available to all dashboards and automations for that bed.

Both settings leave temperatures, power, names and curves in place.

- **Temperatures** — The large number is the target. **Now** shows the measured pad temperature. Gray means the side is off or unavailable.
- **Pillows** — A person icon means occupied. A clear pillow means empty. A dash means uncertain or unavailable. Open **Bed details** to see whether the two sensors may be picking up the same sleeper. Occupancy is independent of heating, cooling and power.
- **Bedding** — Blue light moves toward the foot for cooling and coral light moves toward the pillows for heating. The card [estimates demand](docs/protocol.md#bedding-animation) from confirmed readings. Actual heater and cooler activity is unverified. Enable reduced motion on your device to keep the colors still.
- **Controls** — Tap the large temperature to turn that side on or off. An off side shows its last reported target in gray. Tap **−** or **+** to adjust an active side in 0.5 °C or 1 °F steps. Consecutive taps send one request after a brief pause. To open Home Assistant’s climate panel, tap **•••** and then the **Now** reading.
- **Temperature curve** — Drag a point, tap a time or adjust a temperature. The sliders button shifts all points together and lets you copy the other side. **Save curve** stores the plan. **Follow curve** turns that side on at bedtime and follows the saved temperatures. [See the timing and override guide](docs/temperature-curve.md).
- **Bed details (•••)** — See occupancy, heart rate, breathing rate and room humidity. Tap a reading for its history. Tap the up arrow or press Escape to collapse the details.
- **Bed settings (gear)** — Toggle [**Follow occupancy**](#follow-occupancy) or **Quiet mode**, open **Hub light** to adjust color and brightness, or **Turn off both sides**. Tap outside the popup or press Escape to close it.

For a single bed, the minimal YAML is `type: custom:orion-sleep-card`. All other fields are optional.

```yaml
type: custom:orion-sleep-card
title: Bedroom
right_name: Sam
left_name: Alex
show_vitals: true
# device_id: YOUR_HOME_ASSISTANT_DEVICE_ID
```

## 4. Use the controls

Use the left and right climate entities with the dashboard or standard `climate` actions. Each accepts one target. The hub decides when to heat or cool. Setting a target enables the side. Turning a side back on reuses its current reported target. Turning it off leaves the other side alone. Verify side assignment on your installation.

**Set both temperatures** sends both targets together. In **Developer tools → Actions**, select the bed and enter degrees Celsius. Omitting `right` uses the left target for both sides.

```yaml
action: orion_sleep_local.set_temperatures
data:
  device_id: YOUR_HOME_ASSISTANT_DEVICE_ID
  left: 21.5
  right: 23
```

Standard climate actions use Home Assistant’s configured temperature unit. The two-side action always uses °C. The accepted range is 10–45 °C. A particular bed may apply narrower limits.

Turn on **Follow left curve** or **Follow right curve** to schedule that side. When the side is off, the card shows **Starts at** with its next bedtime. **Skip tonight** cancels one night. Turning off a side during the night keeps it off until the next bedtime.

**Daytime** is an optional fifth point. After **Wake-up**, that side changes to your chosen temperature when the whole bed is empty or at the time you set, whichever comes first. It works independently of **Follow occupancy** and never turns on an off side. Existing curves keep their four points until you tap **Add daytime**. [See an example](docs/temperature-curve.md#daytime).

**After an update** — Restart Home Assistant and refresh the dashboard. Saved curves carry over with enabled ones paused. Check each bedtime and tap **Resume** on the sides you want to start automatically. [Read the upgrade guide](docs/temperature-curve.md#after-an-update).

**Brief disconnects** — If the hub stops reporting during a command, Home Assistant keeps the request in memory for up to 60 seconds. When reports return, it checks whether the change already took effect. It retries only missing steps, with up to three attempts in total. A newer request for the same control replaces a waiting one. A scheduled bedtime can still start the bed during this recovery window.

Requests expire on a longer outage, hub reboot, Home Assistant restart or integration reload. If a command fails, check the current state before trying again. The temperature target can be accepted well before the pad reaches it.

## Troubleshooting and privacy

- **No reports** — Check that the hub connected to the broker on 1883, Home Assistant is on the app listener, and the firewall allows each connection. Check for a public DNS alias or IPv6 answer that could bypass the local override. A retained report cannot complete setup.
- **Unavailable entities** — A broker disconnect or 20 seconds without a valid report marks live readings and controls unavailable. Saved curves remain editable. **Reconnecting…** means an enabled curve is waiting for a fresh report. If a curve shows **Paused**, check the bed and tap **Resume** after it reconnects. A frozen sleep sensor makes that side’s occupancy and vitals unavailable and cancels automatic shutoff.
- **Signal overlap** — One sleeper can trigger both sensors. When the [occupancy filter](docs/protocol.md#sleep-readings) suspects an echo, Home Assistant shows the second side as `unknown` with `possible_echo: true` and hides its rates. The first sensor to respond can be on the other half of the bed. Check orientation when one pillow shows occupied and the other is empty. Automations should check explicitly for `on` or `off`. Sleep readings are unsuitable for medical decisions.
- **Privacy** — Home Assistant may record the history of enabled sensors. Disable unwanted entities or [exclude them from Recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter). Integration diagnostics omit credentials, network addresses, serials, occupancy, and vital signs. Avoid sharing raw MQTT output.
- **Wi-Fi signal** — Enable this diagnostic entity under the device’s entity settings if needed. Firmware appears on the device page.

## Development

Use Python 3.14 and install Mosquitto locally for the loopback test. No bed, DNS changes, or existing MQTT server are needed for the suite.

```sh
uv venv --python 3.14
uv pip install -r requirements-test.txt
.venv/bin/python -m pytest
.venv/bin/ruff check custom_components tests scripts
.venv/bin/ruff format --check custom_components tests scripts
.venv/bin/python scripts/package.py
```

The loopback test runs a temporary broker on an OS-assigned port at `127.0.0.1` and skips when Mosquitto is missing. Other tests use synthetic frames and mocks. The packaging script writes a versioned ZIP and a standalone `orion-sleep-preview.html` under `dist/`.

To record messages from test clients, install Mosquitto 2.x (including `mosquitto_passwd`) and the test dependencies above. Start the [standalone recorder](scripts/mqtt_lab.py) on a trusted, firewalled network.

```sh
.venv/bin/python scripts/mqtt_lab.py
```

The broker listens on all IPv4 interfaces (`0.0.0.0:1883`). **Beds can connect without a username or password.** Anonymous clients can publish to `orion/+/out`, `orion/+/historical/left` and `orion/+/historical/right`, and receive commands on `orion/+/in`. Restrict access to trusted devices because any reachable client can submit readings or read commands.

In Home Assistant, choose **Connect to a separate broker** and enter the dev machine’s LAN address, port `1883`, TLS off, username `lab` and the password from the file shown at startup. Leave the serial blank for discovery. An anonymous connection can subscribe but receives no status, so discovery reports “No fresh Orion reports arrived.” Each broker restart generates a new password. Use **Reconfigure** to update an existing entry.

The `lab` account can read and write `orion/#`. The recorder has a separate read-only account. Credentials and payloads travel in plaintext. Press Ctrl-C to stop the broker and remove its temporary credentials.

Use `--port` to select another free port. Use `--loopback` for unrestricted anonymous clients on `127.0.0.1` or `--demo` to simulate a status, command and ping exchange on loopback and exit. All modes run without an upstream connection.

The terminal and `broker.log` show the first status per bed, then a count of additional reports and the longest gap every 30 seconds. Use `--bucket-seconds 10` for shorter summaries or `--bucket-seconds 0` to see every report. Changing readings such as temperature and uptime stay grouped. Commands, power or target changes, warnings and disconnects appear immediately. The next report flags any pause of at least three seconds and any drop in uptime.

For longer disconnect tests, use `--summary-only`. This saves only `broker.log`, including connections, disconnects, ping events, status counts and telemetry gaps. It skips raw payload and packet recording. The broker still delivers messages normally.

Each run creates a private directory under `dist/mqtt-lab/` or your chosen `--log-dir`. In full mode, `packets.log` keeps Mosquitto’s debug output. The `messages.jsonl` file records `orion/#` deliveries with UTC timestamps, QoS, retain flags and byte counts. Non-UTF-8 payloads use `payload_base64`. Keep these files private.

Logs rotate within a **256 MiB budget per run**. Use `--log-limit-mib 64` to reduce the budget. Each log keeps its current file and up to three backups, from `.1` (newest) to `.3` (oldest). At the default limit, the four message files together retain up to 192 MiB, packet logs 48 MiB and event logs 16 MiB. Summary-only mode uses just the event budget. A record larger than one file is skipped with a warning. Previous run directories are left intact. Use `tail -F` to follow the current file across rotations.

The card ships directly from `custom_components/orion_sleep_local/frontend/orion-sleep-card.js`. No build is required. To run the offline card tests, use Node.js 20 or later.

```sh
npm ci
npx playwright install chromium webkit
npm test
npm test -- --browser=webkit
npm run check:format
```

An optional end-to-end test starts a temporary Home Assistant dashboard on loopback, signs in as a test user, and exercises the card picker, visual editor, curve storage, and controls with an in-memory hub. Run it after setting up the browser tests.

```sh
uv pip install -r requirements-dashboard.txt
.venv/bin/python -m pytest tests/dashboard_smoke.py
```

### Publishing a release

1. Set the stable `X.Y.Z` version in [manifest.json](custom_components/orion_sleep_local/manifest.json). Optionally add `docs/releases/X.Y.Z.md` for the release notes. GitHub generates notes when the file is absent.
2. Push the changes to `main` and wait for [CI](https://github.com/yuxincs/ha-orion-sleep-local/actions/workflows/ci.yml) to pass.
3. Tag the tested commit with `git tag -a vX.Y.Z -m "Orion Sleep Local vX.Y.Z"` and run `git push origin vX.Y.Z`, substituting the version.

The [release workflow](.github/workflows/release.yml) checks that the tag matches the manifest and reruns CI on the tagged commit. It publishes the ZIP, offline preview, and `SHA256SUMS` only after all checks pass.
